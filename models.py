"""Database tables (Figure 4 of the architecture document, plus jobs.error_message)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import JSON, Enum, ForeignKey, String, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

import config

# pool_pre_ping replaces connections that died while RDS was stopped.
engine = create_engine(config.DB_URL, connect_args=config.DB_CONNECT_ARGS, pool_pre_ping=True)
Session = sessionmaker(engine, expire_on_commit=False)

if engine.dialect.name == "sqlite":  # SQLite ignores foreign keys unless told otherwise
    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(72))
    role: Mapped[str] = mapped_column(Enum("user", "admin", name="user_role"), default="user")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Image(Base):
    __tablename__ = "images"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    original_key: Mapped[str] = mapped_column(String(255))
    original_name: Mapped[str] = mapped_column(String(255))
    format: Mapped[str] = mapped_column(String(10))
    size_bytes: Mapped[int]
    width: Mapped[int]
    height: Mapped[int]
    uploaded_at: Mapped[datetime] = mapped_column(default=utcnow)

    user: Mapped[User] = relationship()
    jobs: Mapped[list["Job"]] = relationship(back_populates="image", order_by="Job.id.desc()",
                                             passive_deletes="all")


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    image_id: Mapped[int] = mapped_column(ForeignKey("images.id", ondelete="CASCADE"), index=True)
    operations: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(
        Enum("processing", "done", "failed", name="job_status"), default="processing", index=True)
    output_key: Mapped[str | None] = mapped_column(String(255))
    output_size_bytes: Mapped[int | None]
    processing_ms: Mapped[int | None]
    instance_id: Mapped[str | None] = mapped_column(String(32))
    error_message: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    image: Mapped[Image] = relationship(back_populates="jobs")

    @property
    def interrupted(self):
        """The server running this job was terminated before it could finish (test T6)."""
        return self.status == "processing" and utcnow() - self.created_at > timedelta(minutes=5)
