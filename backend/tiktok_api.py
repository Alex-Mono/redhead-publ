"""
TikTok API клиент для публикации видео.
Требует зарегистрированное приложение на developers.tiktok.com
"""
import os
import json
import requests
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, Dict, List
from dotenv import load_dotenv

load_dotenv()


class TikTokAPI:
    def __init__(self):
        self.client_key = os.getenv('TIKTOK_CLIENT_KEY', '')
        self.client_secret = os.getenv('TIKTOK_CLIENT_SECRET', '')
        self.redirect_uri = os.getenv('TIKTOK_REDIRECT_URI', 'http://localhost:8000/api/tiktok/callback')
        self.base_url = "https://open.tiktokapis.com/v2"
    
    def is_configured(self) -> bool:
        """Проверяет настроен ли TikTok API."""
        return bool(self.client_key and self.client_secret)
    
    def get_auth_url(self, state: str = "") -> str:
        """URL для OAuth авторизации."""
        scope = "video.upload,user.info.basic"
        return (
            f"https://www.tiktok.com/v2/auth/authorize/"
            f"?client_key={self.client_key}"
            f"&scope={scope}"
            f"&response_type=code"
            f"&redirect_uri={self.redirect_uri}"
            f"&state={state}"
        )
    
    def exchange_code_for_token(self, code: str) -> Dict:
        """Обменивает код авторизации на access_token."""
        url = f"{self.base_url}/oauth/token/"
        data = {
            'client_key': self.client_key,
            'client_secret': self.client_secret,
            'code': code,
            'grant_type': 'authorization_code',
            'redirect_uri': self.redirect_uri
        }
        response = requests.post(url, data=data)
        response.raise_for_status()
        return response.json().get('data', {})
    
    def refresh_access_token(self, refresh_token: str) -> Dict:
        """Обновляет access_token."""
        url = f"{self.base_url}/oauth/token/"
        data = {
            'client_key': self.client_key,
            'client_secret': self.client_secret,
            'grant_type': 'refresh_token',
            'refresh_token': refresh_token
        }
        response = requests.post(url, data=data)
        response.raise_for_status()
        return response.json().get('data', {})
    
    def upload_video(self, video_path: Path, access_token: str,
                     title: str, description: str, hashtags: List[str]) -> Dict:
        """
        Загружает видео в TikTok.
        Возвращает publish_id для проверки статуса.
        """
        # Формируем полный текст с хештегами
        hashtags_str = " ".join(f"#{h}" for h in hashtags)
        full_description = f"{description}\n\n{hashtags_str}" if hashtags else description
        
        # Шаг 1: Инициализация загрузки
        init_url = f"{self.base_url}/post/publish/video/init/"
        headers = {
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json'
        }
        
        file_size = video_path.stat().st_size
        
        init_data = {
            "post_info": {
                "title": full_description[:2200],  # TikTok лимит
                "privacy_level": "PUBLIC_TO_EVERYONE",
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
                "brand_content_toggle": False,
                "brand_organic_toggle": False
            },
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": file_size,
                "chunk_size": file_size,
                "total_chunk_count": 1
            }
        }
        
        init_response = requests.post(init_url, headers=headers, json=init_data)
        init_response.raise_for_status()
        init_result = init_response.json().get('data', {})
        
        publish_id = init_result.get('publish_id')
        upload_url = init_result.get('upload_url')
        
        if not publish_id or not upload_url:
            raise RuntimeError(f"TikTok API error: {init_result}")
        
        # Шаг 2: Загрузка файла
        with open(video_path, 'rb') as video_file:
            upload_headers = {
                'Content-Range': f'bytes 0-{file_size-1}/{file_size}',
                'Content-Type': 'video/mp4'
            }
            
            upload_response = requests.put(
                upload_url,
                headers=upload_headers,
                data=video_file
            )
            upload_response.raise_for_status()
        
        return {
            "publish_id": publish_id,
            "status": "uploaded"
        }
    
    def check_publish_status(self, publish_id: str, access_token: str) -> Dict:
        """Проверяет статус публикации."""
        url = f"{self.base_url}/post/publish/status/fetch/"
        headers = {
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json'
        }
        data = {"publish_id": publish_id}
        
        response = requests.post(url, headers=headers, json=data)
        response.raise_for_status()
        return response.json().get('data', {})
    
    def get_user_info(self, access_token: str) -> Dict:
        """Получает информацию о пользователе."""
        url = f"{self.base_url}/user/info/"
        headers = {'Authorization': f'Bearer {access_token}'}
        
        response = requests.get(url, headers=headers)
        response.raise_for_status()
        return response.json().get('data', {}).get('user', {})


# Глобальный инстанс
tiktok_api = TikTokAPI()