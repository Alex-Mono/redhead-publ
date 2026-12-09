"""
База данных для хранения расписания публикаций.
"""
from sqlalchemy import create_engine, Column, Integer, String, DateTime, JSON, Text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from datetime import datetime
from pathlib import Path

Base = declarative_base()

class ScheduledPost(Base):
    __tablename__ = 'scheduled_posts'
    
    id = Column(Integer, primary_key=True)
    video_path = Column(String, nullable=False)
    platform = Column(String, nullable=False)  # tiktok, youtube, youtube_shorts
    title = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    hashtags = Column(JSON, nullable=False)
    
    scheduled_at = Column(DateTime, nullable=False)
    status = Column(String, default='scheduled')  # scheduled, uploading, published, failed, cancelled
    error_message = Column(Text, nullable=True)
    
    # TikTok specific
    tiktok_video_id = Column(String, nullable=True)
    tiktok_publish_id = Column(String, nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    published_at = Column(DateTime, nullable=True)
    
    metadata_json = Column(JSON, nullable=True)


class TikTokAccount(Base):
    __tablename__ = 'tiktok_accounts'
    
    id = Column(Integer, primary_key=True)
    username = Column(String, nullable=False)
    access_token = Column(String, nullable=False)
    refresh_token = Column(String, nullable=False)
    token_expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


# Создаём БД
DB_PATH = Path(__file__).parent.parent / "scheduled_posts.db"
engine = create_engine(f'sqlite:///{DB_PATH}', echo=False)
Base.metadata.create_all(engine)
SessionLocal = sessionmaker(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()