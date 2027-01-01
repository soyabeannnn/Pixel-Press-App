"""One-off commands, run on a server through Session Manager (see README):

    python manage.py create-tables
    python manage.py make-admin someone@example.com
"""
import sys

from sqlalchemy import update

from models import Base, Session, User, engine

match sys.argv[1:]:
    case ["create-tables"]:
        Base.metadata.create_all(engine)
        print("Tables ready:", ", ".join(Base.metadata.tables))
    case ["make-admin", email]:
        with Session.begin() as db:
            changed = db.execute(update(User).where(User.email == email.lower())
                                 .values(role="admin")).rowcount
        sys.exit(None if changed else f"No user is registered as {email}")
    case _:
        sys.exit(__doc__)
