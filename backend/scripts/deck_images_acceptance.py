"""Phase 16e acceptance driver: real deck builds against a scratch database.

Run from the worktree's backend/ with AIVU_ENV_FILE pointing at a scratch .env:
  deck_images_acceptance.py setup                 user, three curricula and lessons
  deck_images_acceptance.py build KEY THEME IDS   one lesson's deck via run_media_build
  deck_images_acceptance.py check DECK_DIR        every slide's spec text is on screen

Phase 16e acceptance (and 16f's before/after): the three lessons are concrete
(bees), technical (dns) and abstract (stoic). Phase 16f adds `memory`, the demo
course's three lessons as one long lesson, so a deck reaches the 8+ teaching
slides where the deck-wide layout variety rule applies. Never point it at the live
database: it refuses unless DATABASE_URL names a port other than 5433/5434.
"""

import json
import logging
import sys
from pathlib import Path

from sqlmodel import Session, select

LESSONS = {
    "bees": (
        "The Honeybee Colony",
        """## One colony, three kinds of bee
A honeybee colony is a single working unit of tens of thousands of insects. The queen is the only fertile female; she lays up to two thousand eggs a day in summer and her scent holds the colony together. Workers are sterile females that do almost everything else: they clean cells, feed larvae, build wax comb, guard the entrance and forage. Drones are males whose only role is to mate with a queen from another colony. A worker's job changes with age, from nurse inside the hive to forager in the field.

## The waggle dance
A forager that finds a rich patch of flowers returns and dances on the vertical comb. She runs a straight line while waggling her body, then loops back and repeats. The angle of the run against vertical gives the direction of the food relative to the sun, and the length of the waggle phase encodes the distance. Karl von Frisch decoded this language in the 1940s. Other workers follow the dancer, smell the nectar she carries and fly straight to the source.

## Wax comb and stored honey
Young workers secrete flakes of wax from glands under the abdomen and chew them into hexagonal cells. The hexagon uses the least wax to enclose the most space and shares every wall with a neighbour. Cells hold eggs, larvae, pollen and honey. Honey is nectar that bees have concentrated by fanning their wings until most of the water evaporates, then sealed under a wax cap. A strong colony stores far more honey than it needs for winter.

## Pollination and farming
While collecting nectar and pollen, bees carry pollen from flower to flower and fertilise the plants. Almonds, apples, blueberries and many seed crops depend heavily on this service. Beekeepers move hives into orchards during bloom, and growers pay for the visits. Losses of colonies to mites, viruses, pesticides and poor forage therefore matter to food supply as well as to the bees themselves.
""",
    ),
    "dns": (
        "How DNS Resolves a Name",
        """## Names for people, numbers for machines
Computers on the internet reach each other by IP address, but people remember names such as example.org. The Domain Name System is the distributed directory that turns a name into an address. No single server knows every name. Instead the namespace is a tree: the root at the top, top-level domains like org and com below it, and each organisation's own zone beneath those. Authority is delegated down the tree, so each zone's owner runs the servers that answer for it.

## The recursive resolver
When a browser needs an address it asks a recursive resolver, usually run by the internet provider or a public service. The resolver does the legwork. It first checks its cache. If the answer is not there, it asks a root server, which replies with the servers for the top-level domain. It then asks those servers, which point it to the domain's authoritative servers, and finally asks those for the record itself. The resolver returns the address to the browser.

## Records and their kinds
An authoritative server answers with resource records. An A record holds an IPv4 address and an AAAA record an IPv6 address. A CNAME record says that one name is an alias for another. MX records name the mail servers for a domain, and TXT records carry free text used for verification and email policy. NS records name the servers that are authoritative for a zone, which is how delegation from parent to child is written down.

## Caching and time to live
Every record carries a time to live, a number of seconds for which a resolver may keep it. Caching is what makes DNS fast and keeps the root servers from being overwhelmed: most lookups are answered from memory in a millisecond. The cost is staleness. When an administrator changes a record, resolvers that cached the old value keep using it until the time to live runs out, which is why changes are planned with a short time to live in advance.
""",
    ),
    "stoic": (
        "Stoic Ethics: What Is Up to Us",
        """## The dichotomy of control
Epictetus opens his Handbook by dividing everything into two groups: what is up to us and what is not. Our judgments, intentions, desires and aversions are up to us. Our body, property, reputation and the actions of other people are not. The Stoics argued that most distress comes from treating the second group as if it were the first, and that attention belongs where our choices actually make a difference.

## Virtue as the only good
For the Stoics, the only true good is virtue: wisdom, justice, courage and moderation. Health, wealth and pleasure are preferred indifferents. It is natural and reasonable to choose them, but they do not make a life good or bad. A person can lose all of them and still act well. This claim sounds severe, yet its point is freedom: a good life cannot be taken away by misfortune.

## Emotions follow judgments
The Stoics held that strong passions such as anger and fear come from judgments we assent to, often too quickly. An insult hurts because we judge that it harms us. By examining the impression before agreeing with it, a person can respond calmly instead of being carried along. Seneca's essay on anger is a long practical study of this idea, with advice for slowing down before acting.

## Daily practice
Stoicism was meant to be practised, not only studied. Seneca describes an evening review in which he asks what fault he corrected that day and where he could do better. Marcus Aurelius wrote private notes to remind himself of his principles while ruling an empire. Imagining losses in advance, rehearsing a difficult conversation and reading a short passage each morning are exercises that later traditions, including modern cognitive therapy, borrowed.
""",
    ),
}


_DEMO = Path(__file__).resolve().parents[2] / "install" / "demo" / "lessons"
LESSONS["memory"] = (
    "How Memory Works",
    "\n\n".join(p.read_text(encoding="utf-8") for p in sorted(_DEMO.glob("*.md"))),
)


def _refuse_live() -> None:
    from app.config import settings

    if any(f":{p}/" in settings.database_url for p in (5433, 5434)):
        raise SystemExit("refusing: DATABASE_URL points at the dev or live database")


def check(deck_dir: str) -> None:
    """Compare each slide's own text in spec.json with the rendered index.html."""
    import html as htmlmod
    import re
    from pathlib import Path

    from app.deck_template import PAYLOAD_FIELDS, TEACHING_TYPES, dropped_fields

    d = Path(deck_dir)
    spec = json.loads((d / "spec.json").read_text())
    page = htmlmod.unescape(re.sub(r"<[^>]+>", " ", (d / "index.html").read_text()))
    page = " ".join(page.split())
    credits = (
        json.loads((d / "images" / "credits.json").read_text())
        if (d / "images" / "credits.json").exists()
        else []
    )
    problems, n_img, modes = [], 0, {}
    keys = (
        "heading",
        "subtitle",
        *sorted(PAYLOAD_FIELDS),
        "label",
        "detail",
        "title",
        "points",
        "when",
        "value",
        "x",
        "y",
    )

    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, list):
            for v in value:
                yield from strings(v)
        elif isinstance(value, dict):
            for k in keys:
                if k in value:
                    yield from strings(value[k])

    for i, slide in enumerate(spec["slides"], start=2):
        for text in strings({k: slide[k] for k in keys if k in slide}):
            norm = " ".join(text.split())
            if norm and norm not in page:
                problems.append(f"slide {i} ({slide['type']}): missing {norm[:60]!r}")
        problems += [f"slide {i}: layout hides {f}" for f in dropped_fields(slide)]
        if slide.get("image"):
            n_img += 1
            modes[slide.get("image_mode")] = modes.get(slide.get("image_mode"), 0) + 1
            if not slide.get("credit") or slide["credit"] not in page:
                problems.append(f"slide {i}: image without an on-screen credit")
    teaching = sum(1 for s in spec["slides"] if s.get("type") in TEACHING_TYPES)
    bad_lic = [c["file"] for c in credits if c.get("license") not in {"cc0", "pdm", "by", "by-sa"}]
    print(
        json.dumps(
            {
                "deck": d.name,
                "teaching_slides": teaching,
                "images": n_img,
                "modes": modes,
                "share": round(n_img / teaching, 2) if teaching else 0,
                "credits_entries": len(credits),
                "bad_licences": bad_lic,
                "types": [s["type"] for s in spec["slides"]],
                "problems": problems,
            },
            indent=1,
        )
    )


def setup() -> None:
    _refuse_live()
    from app import database
    from app.migrate import migrate
    from app.models import Curriculum, CurriculumStatus, Lesson, LessonStatus, Role, User
    from app.security import hash_password

    migrate()
    with Session(database.engine) as db:
        user = db.exec(select(User).where(User.email == "accept@example.org")).first()
        if not user:
            user = User(
                email="accept@example.org",
                hashed_password=hash_password("not-a-real-password-16e"),
                role=Role.admin,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        ids = {}
        for key, (title, body) in LESSONS.items():
            have = db.exec(select(Lesson).where(Lesson.lesson_uid == f"accept-{key}")).first()
            if have:  # re-running setup adds only the lessons that are missing
                ids[key] = {
                    "curriculum_id": have.curriculum_id,
                    "lesson_id": have.id,
                    "user_id": user.id,
                }
                continue
            cur = Curriculum(
                owner_id=user.id,
                title=title,
                subject=title,
                description=title,
                structure={
                    "modules": [{"title": title, "objectives": [], "lessons": [{"title": title}]}]
                },
                granularity="lesson",
                status=CurriculumStatus.active,
            )
            db.add(cur)
            db.commit()
            db.refresh(cur)
            lesson = Lesson(
                curriculum_id=cur.id,
                module_idx=0,
                lesson_idx=0,
                lesson_uid=f"accept-{key}",
                title=title,
                body=body,
                citations=[],
                status=LessonStatus.ready,
            )
            db.add(lesson)
            db.commit()
            db.refresh(lesson)
            ids[key] = {"curriculum_id": cur.id, "lesson_id": lesson.id, "user_id": user.id}
    print(json.dumps(ids))


def build(key: str, theme: str) -> None:
    from app import deck_build

    _refuse_live()
    ids = json.load(open(sys.argv[4]))[key]
    deck_build.run_media_build(
        ids["curriculum_id"], ids["user_id"], only_missing=False, theme=theme
    )
    from app import database
    from app.models import LessonAsset

    with Session(database.engine) as db:
        a = db.exec(select(LessonAsset).where(LessonAsset.lesson_id == ids["lesson_id"])).first()
        print(json.dumps({"key": key, "status": str(a.status), "path": a.path, "error": a.error}))


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if sys.argv[1] == "setup":
        setup()
    elif sys.argv[1] == "check":
        check(sys.argv[2])
    else:
        build(sys.argv[2], sys.argv[3])
