"""Seed a pre-Alembic database through an old commit's own models (see README.md)."""

from sqlmodel import Session

from app import models as m
from app.database import engine

STRUCTURE = {
    "modules": [
        {
            "title": "Module 1: Foundations",
            "lessons": [
                {"title": "Lesson 1: What a fixture is", "objectives": ["Explain a fixture"]},
                {"title": "Lesson 2: Why adoption matters", "objectives": ["Describe adoption"]},
            ],
        }
    ]
}


def has(name: str) -> bool:
    return hasattr(m, name)


with Session(engine) as s:
    admin = m.User(email="admin@fixture.test", hashed_password="x" * 60, display_name="Admin",
                   role=m.Role.admin)  # fmt: skip
    learner = m.User(email="learner@fixture.test", hashed_password="y" * 60, display_name="Lea")
    s.add(admin)
    s.add(learner)
    s.commit()
    cur = m.Curriculum(owner_id=learner.id, title="Fixture course", subject="Testing",
                       structure=STRUCTURE)  # fmt: skip
    s.add(cur)
    s.commit()
    s.add(m.Session(owner_id=learner.id, curriculum_id=cur.id, title="Chat"))
    s.add(m.ActivityLog(user_id=admin.id, action="login", description="fixture"))
    s.add(m.ModelConfig())  # what opening Admin -> Model Router did on these versions
    if has("Source"):
        s.add(m.Source(owner_id=learner.id, curriculum_id=cur.id, kind=m.SourceKind.txt, title="Notes",
                       status=m.SourceStatus.embedded, extracted_text="Fixture source text."))  # fmt: skip
    if has("Lesson"):
        for i in range(2):
            s.add(m.Lesson(curriculum_id=cur.id, module_idx=0, lesson_idx=i,
                           title=f"Lesson {i + 1}", body="Body text.", status=m.LessonStatus.ready))  # fmt: skip
    if has("ReviewCard"):
        s.add(m.ReviewCard(user_id=learner.id, curriculum_id=cur.id, objective="Explain a fixture"))
    s.commit()
print("seeded")
