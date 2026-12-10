"""
Планировщик публикаций.
Использует APScheduler для запуска задач по расписанию.
"""
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger
from datetime import datetime, timedelta
from pathlib import Path
import json

from database import SessionLocal, ScheduledPost, TikTokAccount
from tiktok_api import tiktok_api


class PublishScheduler:
    def __init__(self):
        self.scheduler = BackgroundScheduler()
        self.scheduler.start()
        print("📅 Планировщик публикаций запущен")
    
    def add_publish_job(self, post_id: int, scheduled_at: datetime):
        """Добавляет задачу на публикацию."""
        self.scheduler.add_job(
            self.execute_publish,
            trigger=DateTrigger(run_date=scheduled_at),
            args=[post_id],
            id=f"publish_{post_id}",
            replace_existing=True,
            misfire_grace_time=3600  # 1 час допуска
        )
        print(f"📅 Задача #{post_id} запланирована на {scheduled_at}")
    
    def remove_publish_job(self, post_id: int):
        """Удаляет задачу из планировщика."""
        job_id = f"publish_{post_id}"
        try:
            self.scheduler.remove_job(job_id)
            print(f"📅 Задача #{post_id} удалена")
        except Exception as e:
            print(f"⚠️ Ошибка удаления задачи #{post_id}: {e}")
    
    def execute_publish(self, post_id: int):
        """Выполняет публикацию."""
        db = SessionLocal()
        try:
            post = db.query(ScheduledPost).filter(ScheduledPost.id == post_id).first()
            if not post or post.status != 'scheduled':
                return
            
            # Обновляем статус
            post.status = 'uploading'
            db.commit()
            
            # Проверяем путь к видео
            video_path = Path(post.video_path)
            if not video_path.exists():
                post.status = 'failed'
                post.error_message = f"Видео не найдено: {video_path}"
                db.commit()
                return
            
            # Получаем TikTok аккаунт
            account = db.query(TikTokAccount).first()
            if not account:
                post.status = 'failed'
                post.error_message = "TikTok аккаунт не подключён"
                db.commit()
                return
            
            # Проверяем токен
            if datetime.utcnow() >= account.token_expires_at:
                # Пробуем обновить токен
                try:
                    new_data = tiktok_api.refresh_access_token(account.refresh_token)
                    account.access_token = new_data['access_token']
                    account.refresh_token = new_data.get('refresh_token', account.refresh_token)
                    account.token_expires_at = datetime.utcnow() + timedelta(
                        seconds=new_data.get('expires_in', 7200)
                    )
                    db.commit()
                except Exception as e:
                    post.status = 'failed'
                    post.error_message = f"Token expired: {str(e)}"
                    db.commit()
                    return
            
            # Загружаем видео
            try:
                result = tiktok_api.upload_video(
                    video_path=video_path,
                    access_token=account.access_token,
                    title=post.title,
                    description=post.description,
                    hashtags=post.hashtags
                )
                
                post.tiktok_publish_id = result['publish_id']
                db.commit()
                
                # Ждём обработки (TikTok обрабатывает 1-5 минут)
                import time
                time.sleep(120)  # 2 минуты ожидания
                
                # Проверяем статус
                status = tiktok_api.check_publish_status(
                    result['publish_id'],
                    account.access_token
                )
                
                if status.get('status') == 'PUBLISH_COMPLETE':
                    post.status = 'published'
                    post.published_at = datetime.utcnow()
                    post.tiktok_video_id = status.get('publicly_available_post_id', '')
                else:
                    post.status = 'failed'
                    post.error_message = f"Publish status: {status.get('status')}"
                
                db.commit()
                
            except Exception as e:
                post.status = 'failed'
                post.error_message = str(e)[:500]
                db.commit()
        
        except Exception as e:
            print(f"❌ Ошибка публикации #{post_id}: {e}")
        finally:
            db.close()
    
    def get_scheduled_jobs(self) -> list:
        """Возвращает список запланированных задач."""
        return [
            {
                "id": job.id,
                "next_run_time": str(job.next_run_time),
            }
            for job in self.scheduler.get_jobs()
        ]


# Глобальный инстанс
publish_scheduler = PublishScheduler()