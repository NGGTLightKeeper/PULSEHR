# Copyright NGGT.LightKeeper. All Rights Reserved.

from __future__ import annotations

import math
import random
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from Apps.API import surveys
from Apps.API.models import (
    Answer,
    AttemptStatus,
    Channel,
    Department,
    DispatchStatus,
    Feedback,
    FeedbackCategory,
    FeedbackStatus,
    NotificationAttempt,
    NotificationDispatch,
    PushSubscription,
    Question,
    QuestionKind,
    Survey,
    SurveyMode,
    SurveyParticipation,
    SurveyResponse,
    SurveyStatus,
    User,
    UserRole,
)

DEMO_DOMAIN = "demo.pulsehr.local"
DEMO_HR = "hr_demo"
DEMO_HR_PHONE = "+12025550100"
DEMO_HR_COLLEAGUE = "m.bennett"
DEMO_EMPLOYEE = "a.parker"


# Company

# Divisions with their departments: (name, headcount, mood). The mood shifts the scores of the
# department. Executive Office and Legal stay below the anonymity threshold on purpose.
DEPARTMENTS = {
    "Corporate": [("Executive Office", 4, 1.0), ("HR", 7, 0.8), ("Finance", 9, 0.2), ("Legal", 3, 0.5)],
    "Manufacturing": [
        ("Production Line 1", 28, -0.5), ("Production Line 2", 24, -1.4),
        ("Quality Assurance", 10, 0.0), ("Warehouse and Logistics", 18, -0.8),
    ],
    "Sales": [("Enterprise Sales", 14, 0.4), ("Regional Sales", 12, -0.3), ("Marketing", 8, 0.4)],
    "IT": [("Engineering", 16, 1.2), ("Infrastructure", 8, 0.3), ("IT Support", 9, -0.2)],
}

# Accounts with known logins for the demo: (department, first name, last name, username, email, role).
FIXED_PEOPLE = [
    ("HR", "Eleanor", "Reed", DEMO_HR, f"hr@{DEMO_DOMAIN}", UserRole.HR),
    ("HR", "Morgan", "Bennett", DEMO_HR_COLLEAGUE, f"{DEMO_HR_COLLEAGUE}@{DEMO_DOMAIN}", UserRole.HR),
    ("IT Support", "Alex", "Parker", DEMO_EMPLOYEE, f"{DEMO_EMPLOYEE}@{DEMO_DOMAIN}", UserRole.EMPLOYEE),
]

FIRST_NAMES = [
    "Aaliyah", "Adrian", "Amelia", "Avery", "Bailey", "Cameron", "Casey", "Chloe", "Dylan", "Elijah", "Ellis",
    "Ethan", "Evelyn", "Finley", "Grace", "Harper", "Henry", "Isabel", "Jamal", "Jordan", "Kai", "Leah",
    "Liam", "Logan", "Maya", "Miles", "Naomi", "Noah", "Olivia", "Owen", "Peyton", "Quinn", "Riley", "Rowan",
    "Samira", "Sofia", "Taylor", "Tessa", "William", "Zoe",
]
LAST_NAMES = [
    "Adams", "Ali", "Anderson", "Baker", "Banks", "Bell", "Brooks", "Campbell", "Carter", "Chen", "Clark",
    "Cohen", "Collins", "Cooper", "Cruz", "Davis", "Diaz", "Edwards", "Evans", "Flores", "Foster", "Garcia",
    "Gray", "Green", "Harris", "Hayes", "Hill", "Howard", "Hughes", "Jackson", "Khan", "Kim", "King", "Lewis",
    "Martin", "Miller", "Mitchell", "Moore", "Nguyen", "Ortiz", "Patel", "Perez", "Price", "Ramirez", "Reed",
    "Rivera", "Robinson", "Ross", "Sanders", "Scott", "Shah", "Singh", "Stewart", "Sullivan", "Thomas", "Turner",
    "Walker", "Ward", "Watson", "Williams", "Wilson", "Wright", "Young",
]

# Browsers of the demo push subscriptions.
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36 Edg/142.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0",
]


# Surveys

MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)

# Company mood and the completion rate of the monthly eNPS surveys, oldest first: a dip in the
# second month, then a steady rise.
ENPS_MONTHS = [(-0.5, 0.56), (-0.9, 0.6), (-0.4, 0.66), (0.0, 0.71), (0.3, 0.76), (0.6, 0.8)]

WEEKLY_STRUCTURE = [
    {
        "key": "load",
        "kind": "scale",
        "text": "How was your workload this week?",
        "scale_min": 1,
        "scale_max": 5,
        "min_label": "Very light",
        "max_label": "Too heavy",
        "rules": [{"operator": "range", "min": 4, "max": 5, "target": "reasons"}],
    },
    {
        "key": "mood",
        "kind": "single",
        "text": "How are you feeling at the end of the week?",
        "options": [{"key": "good", "text": "Great"}, {"key": "ok", "text": "Fine"}, {"key": "bad", "text": "Drained"}],
        "rules": [{"operator": "always", "target": "easier"}],
    },
    {
        "key": "reasons",
        "kind": "multiple",
        "text": "What adds the most to your workload?",
        "options": [
            {"key": "people", "text": "Understaffing"},
            {"key": "deadlines", "text": "Tight deadlines"},
            {"key": "meetings", "text": "Meetings"},
            {"key": "tools", "text": "Difficult tools"},
        ],
    },
    {"key": "easier", "kind": "text", "text": "What would make next week easier?", "is_required": False},
]

PRODUCTION_STRUCTURE = [
    {
        "key": "place",
        "kind": "scale",
        "text": "How would you rate the conditions at your workstation?",
        "scale_min": 1,
        "scale_max": 5,
        "min_label": "Very poor",
        "max_label": "Excellent",
        "rules": [{"operator": "range", "min": 1, "max": 3, "target": "issues"}, {"operator": "always", "target": "safety"}],
    },
    {
        "key": "issues",
        "kind": "multiple",
        "text": "What makes your work hardest?",
        "options": [
            {"key": "heat", "text": "Temperature"},
            {"key": "noise", "text": "Noise"},
            {"key": "equipment", "text": "Outdated equipment"},
            {"key": "light", "text": "Poor lighting"},
            {"key": "space", "text": "Crowded aisles and clutter"},
        ],
    },
    {
        "key": "safety",
        "kind": "single",
        "text": "Do you have enough personal protective equipment?",
        "options": [{"key": "always", "text": "Always"}, {"key": "usually", "text": "Usually"}, {"key": "lack", "text": "Often not enough"}],
    },
    {"key": "first", "kind": "text", "text": "What should we improve first on the floor?", "is_required": False},
]

TRAINING_STRUCTURE = [
    {
        "key": "done",
        "kind": "single",
        "text": "Have you completed this year's workplace safety training?",
        "options": [{"key": "yes", "text": "Yes, in full"}, {"key": "part", "text": "Partially"}, {"key": "no", "text": "Not yet"}],
        "rules": [{"operator": "chosen", "option": "no", "target": "why"}],
    },
    {"key": "useful", "kind": "scale", "text": "How useful was the training?", "scale_min": 1, "scale_max": 5, "min_label": "Not useful", "max_label": "Very useful"},
    {
        "key": "comment",
        "kind": "text",
        "text": "What should we add to the training?",
        "is_required": False,
        "rules": [{"operator": "always", "target": None}],
    },
    {
        "key": "why",
        "kind": "single",
        "text": "What kept you from completing the training?",
        "options": [{"key": "time", "text": "I did not have time"}, {"key": "dates", "text": "I did not know the deadline"}, {"key": "schedule", "text": "The schedule did not work for me"}],
    },
]

TOOLS_STRUCTURE = [
    {
        "key": "overall",
        "kind": "scale",
        "text": "How easy is it to work with the tools you have today?",
        "scale_min": 1,
        "scale_max": 5,
        "min_label": "Very difficult",
        "max_label": "Very easy",
        "rules": [{"operator": "range", "min": 1, "max": 2, "target": "pain"}],
    },
    {
        "key": "laptop",
        "kind": "single",
        "text": "Are you satisfied with your work computer?",
        "options": [{"key": "yes", "text": "Completely"}, {"key": "mostly", "text": "Mostly"}, {"key": "no", "text": "No, I need a replacement"}],
        "rules": [{"operator": "always", "target": "wish"}],
    },
    {
        "key": "pain",
        "kind": "multiple",
        "text": "Which tools cause the most friction?",
        "options": [
            {"key": "vpn", "text": "Slow VPN"},
            {"key": "access", "text": "Access and approvals"},
            {"key": "tracker", "text": "Task tracker"},
            {"key": "mail", "text": "Email and calendar"},
        ],
    },
    {"key": "wish", "kind": "text", "text": "What tool are you missing?", "is_required": False},
]

ONBOARDING_STRUCTURE = [
    {"key": "clear", "kind": "scale", "text": "How clear was your onboarding during the first two weeks?", "scale_min": 1, "scale_max": 5},
    {
        "key": "mentor",
        "kind": "single",
        "text": "Were you assigned a mentor?",
        "options": [{"key": "yes", "text": "Yes"}, {"key": "no", "text": "No"}],
        "rules": [{"operator": "chosen", "option": "no", "target": "advice"}],
    },
    {"key": "mentor_rate", "kind": "scale", "text": "How helpful was your mentor while you were settling in?", "scale_min": 1, "scale_max": 5},
    {"key": "advice", "kind": "text", "text": "How could we improve onboarding for new hires?", "is_required": False},
]

PARTY_STRUCTURE = [
    {
        "key": "format",
        "kind": "multiple",
        "text": "Which format would you prefer for the year-end event?",
        "options": [
            {"key": "dinner", "text": "Dinner at a restaurant"},
            {"key": "quest", "text": "Escape room or team game"},
            {"key": "family", "text": "Family-friendly event"},
            {"key": "office", "text": "Evening at the office"},
        ],
    },
    {"key": "event_wish", "kind": "text", "text": "What would you like us to include?", "is_required": False},
]

# Scales where a high value is the bad answer.
REVERSED_SCALES = {"load"}

# Free-form answers by question key.
TEXT_ANSWERS = {
    "improve": [
        "Publish shift changes earlier. We often hear about them the day before.",
        "Review pay against the cost of living. It has been two years since the last review.",
        "Fix ventilation on the production floor. Summer shifts are hard to get through.",
        "Cut down on paperwork. Nobody reads half the forms.",
        "Explain decisions before rolling them out.",
        "Replace the hand tools that keep breaking.",
        "Give staff some notice before moving them to another line.",
        "Reduce month-end overtime or pay for the extra hours.",
        "Add a break room and a hot meal option for the evening shift.",
        "Make bonus criteria clear. People do not know why payouts change.",
        "Fill the two open roles on our five-person team.",
        "Talk with staff more often so we can ask questions.",
    ],
    "raise": [
        "A clear path to a promotion.",
        "Company-funded courses and conferences.",
        "Flexible hours a couple of days a week.",
        "Regular feedback from my manager throughout the year.",
        "Extra paid time off for long-serving employees.",
        "Health coverage that includes dependents.",
        "Fewer meetings and more time for focused work.",
        "Up-to-date equipment at our workstations.",
        "A fitness or meal allowance.",
        "A transparent bonus structure.",
    ],
    "like": [
        "The team always steps in when someone needs help.",
        "Predictable hours and reliable pay.",
        "Interesting projects and room to grow within the company.",
        "My manager listens and advocates for the team.",
        "People on my team get along well.",
        "Leadership acts on suggestions from the floor.",
        "A comfortable office and reliable equipment.",
        "Flexible hours and the option to work from home when needed.",
        "Thoughtful onboarding and mentoring for new hires.",
        "It feels like our work makes a difference.",
    ],
    "easier": [
        "Fewer last-minute requests on Friday afternoon.",
        "Fill the open role on our team.",
        "Move the team meeting to Tuesday morning.",
        "Tell us which tasks to prioritize.",
        "Cancel the meetings we can handle by email.",
    ],
    "first": [
        "Add cooling or at least fans near the assembly line.",
        "Replace the machine on line three. It breaks down every other day.",
        "Clear out the storage area and unblock the aisles.",
        "Make gloves and safety glasses easier to collect.",
        "Improve the lighting above the workstations.",
        "Soundproof the compressor room.",
    ],
    "comment": [
        "More hands-on practice and fewer slides.",
        "Discuss incidents that actually happened on our floor.",
        "Make an online version available to the evening shift.",
        "Add a separate section on first aid.",
    ],
    "wish": [
        "A shared knowledge base so answers are easier to find.",
        "Reliable access to test environments.",
        "A second monitor.",
        "Self-service access requests.",
        "One ticketing system instead of email.",
    ],
}

# Chance to react to a notification of the channel and the reaction delay range, in minutes.
REACTIONS = {
    Channel.PUSH: (0.62, 2, 360),
    Channel.TELEGRAM: (0.5, 5, 600),
    Channel.EMAIL: (0.35, 30, 2880),
}


# Feedback

# (days ago, category, text, anonymous, status, HR reply, sent by the demo employee).
FEEDBACK = [
    (118, FeedbackCategory.PROBLEM, "The locker room on line two has been without hot water for three weeks.", True, FeedbackStatus.CLOSED, "", False),
    (104, FeedbackCategory.IDEA, "Could we publish the cafeteria menu a week ahead?", False, FeedbackStatus.CLOSED, "Thanks for the suggestion. The menu now goes up in the staff chat on Mondays.", False),
    (96, FeedbackCategory.PROBLEM, "The support team's laptops keep freezing when we use the new CRM.", False, FeedbackStatus.CLOSED, "We approved six replacement laptops. They should arrive within a month.", True),
    (88, FeedbackCategory.OTHER, "I'd like a company event that employees can bring their families to.", True, FeedbackStatus.CLOSED, "", False),
    (81, FeedbackCategory.GRATITUDE, "Thanks to HR for turning around my employment verification letter so quickly.", False, FeedbackStatus.CLOSED, "Happy to help!", False),
    (73, FeedbackCategory.PROBLEM, "A shift supervisor raises their voice at staff in front of the team.", True, FeedbackStatus.IN_PROGRESS, "", False),
    (66, FeedbackCategory.IDEA, "Could we move our 8:30 standup to 9:30? Half the team commutes from outside the city.", False, FeedbackStatus.CLOSED, "We'll move it to 9:30 starting next month.", False),
    (59, FeedbackCategory.PROBLEM, "The warehouse needs more forklifts. Trucks wait an hour to unload.", False, FeedbackStatus.IN_PROGRESS, "We sent the request to the logistics director and are waiting on a budget decision.", False),
    (52, FeedbackCategory.OTHER, "Where can I find the rules for calculating quarterly bonuses?", False, FeedbackStatus.CLOSED, "The policy is now in the Documents section of the company portal.", False),
    (45, FeedbackCategory.IDEA, "Could the company offer an optional public speaking workshop?", False, FeedbackStatus.IN_PROGRESS, "We're putting a group together and will share dates soon.", True),
    (41, FeedbackCategory.GRATITUDE, "Thanks to IT for restoring email the same evening it went down.", True, FeedbackStatus.CLOSED, "", False),
    (36, FeedbackCategory.PROBLEM, "It reached 93°F on line one this summer. The fans were not enough.", True, FeedbackStatus.IN_PROGRESS, "", False),
    (30, FeedbackCategory.IDEA, "Could we pair new production staff with experienced colleagues?", False, FeedbackStatus.CLOSED, "The production mentoring program starts in January. Thanks for the idea.", False),
    (24, FeedbackCategory.OTHER, "Will there be a cost-of-living pay adjustment next year?", True, FeedbackStatus.NEW, "", False),
    (19, FeedbackCategory.PROBLEM, "It takes two weeks to get a parking permit. Can we shorten that?", False, FeedbackStatus.IN_PROGRESS, "We're asking Security whether it can speed up the process.", False),
    (15, FeedbackCategory.GRATITUDE, "Thanks to the sales manager for backing us through a tough quarter.", False, FeedbackStatus.CLOSED, "We've passed along your note. Thank you.", False),
    (12, FeedbackCategory.IDEA, "Could we add more microwaves? The whole shift shares two.", True, FeedbackStatus.NEW, "", False),
    (9, FeedbackCategory.PROBLEM, "Our paycheck was two days late again, and nobody told us why.", True, FeedbackStatus.NEW, "", False),
    (7, FeedbackCategory.IDEA, "Please add a question about remote work to a future survey.", False, FeedbackStatus.NEW, "", False),
    (5, FeedbackCategory.OTHER, "Where can I see next year's holiday schedule?", False, FeedbackStatus.IN_PROGRESS, "We'll confirm it by December 15 and send it out by email.", False),
    (3, FeedbackCategory.GRATITUDE, "Thanks for the new chairs for the support team!", False, FeedbackStatus.NEW, "", True),
    (2, FeedbackCategory.PROBLEM, "The projector in the third-floor meeting room is broken.", False, FeedbackStatus.NEW, "", False),
    (1, FeedbackCategory.OTHER, "The year-end workload is wearing everyone out.", True, FeedbackStatus.NEW, "", False),
]


# Demo employee with the moments their notification channels appeared.
@dataclass
class Person:
    user: User
    mood: float
    push_since: datetime | None = None
    telegram_since: datetime | None = None
    left_at: datetime | None = None

    # Return the channels the person could get at the moment, in cascade order.
    def channels(self, moment: datetime) -> list[str]:
        channels = []
        if self.push_since and self.push_since <= moment:
            channels.append(Channel.PUSH)
        if self.telegram_since and self.telegram_since <= moment:
            channels.append(Channel.TELEGRAM)
        channels.append(Channel.EMAIL)
        return channels

    def employed(self, moment: datetime) -> bool:
        return self.user.date_joined <= moment and (self.left_at is None or self.left_at > moment)


# Fill the database with a demo company: departments, employees with their channels, half a year of
# eNPS surveys, surveys for departments, running, scheduled and draft surveys, notification history
# and feedback. Notifications of the demo are finished, so the notification service sends nothing.
class Command(BaseCommand):
    help = "Create demo data: a company with employees, surveys with answers, notification history and feedback."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--reset", action="store_true", help="Clear the whole database before creating the demo data")

    def handle(self, *args, **options) -> None:
        if options["reset"]:
            call_command("flush", interactive=False, verbosity=0)
        elif User.objects.filter(email=f"hr@{DEMO_DOMAIN}").exists():
            raise CommandError("Demo data already exists. Run with --reset to clear the database and create it again.")

        self.rng = random.Random(42)
        self.now = timezone.now()
        with transaction.atomic():
            departments = self._create_departments()
            people = self._create_people(departments)
            self._create_push_subscriptions(people)
            counts = self._create_surveys(people, departments)
            feedback = self._create_feedback(people)

        active = sum(1 for person in people if person.user.is_active)
        self.stdout.write(self.style.SUCCESS(
            f"Demo data created: {len(departments)} departments, {active} employees, "
            f"{counts[0]} surveys, {counts[1]} responses, {feedback} feedback messages.\n"
            f"HR: {DEMO_HR} (hr@{DEMO_DOMAIN}) or {DEMO_HR_COLLEAGUE}; employee: {DEMO_EMPLOYEE}. "
            "Without SMTP the sign-in codes are printed to the console."
        ))

    def _days_ago(self, days: float, hour: int = 10) -> datetime:
        moment = timezone.localtime(self.now - timedelta(days=days))
        return moment.replace(hour=hour, minute=self.rng.randint(0, 59), second=0, microsecond=0)

    # Company

    # Create the divisions and departments; return {department name: (department, headcount, mood)}.
    def _create_departments(self) -> dict[str, tuple[Department, int, float]]:
        departments = {}
        for division, children in DEPARTMENTS.items():
            parent = Department.objects.create(name=division)
            for name, headcount, mood in children:
                departments[name] = (Department.objects.create(name=name, parent=parent), headcount, mood)
        return departments

    # Pick an English-language name for a demo employee.
    def _random_name(self) -> tuple[str, str]:
        return self.rng.choice(FIRST_NAMES), self.rng.choice(LAST_NAMES)

    def _unique(self, base: str, used: set[str]) -> str:
        value, number = base, 1
        while value in used:
            number += 1
            value = f"{base}{number}"
        used.add(value)
        return value

    # Create the employees of every department with phones, Telegram and the dates they joined;
    # a few newcomers and a few people who already left make the directory realistic.
    def _create_people(self, departments: dict[str, tuple[Department, int, float]]) -> list[Person]:
        rng = self.rng
        fixed_usernames = {item[3] for item in FIXED_PEOPLE}
        usernames = set(fixed_usernames)
        telegram_names: set[str] = set()
        people = []

        for name, (department, headcount, mood) in departments.items():
            fixed = [item for item in FIXED_PEOPLE if item[0] == name]
            for index in range(headcount):
                is_fixed = index < len(fixed)
                if is_fixed:
                    _, first, last, username, email, role = fixed[index]
                else:
                    first, last = self._random_name()
                    username = self._unique(f"{first[0].lower()}.{last.lower()}", usernames)
                    email, role = f"{username}@{DEMO_DOMAIN}", UserRole.EMPLOYEE

                newcomer = not is_fixed and rng.random() < 0.07
                joined = self._days_ago(rng.uniform(10, 75) if newcomer else rng.uniform(200, 2200), hour=9)
                # Use fictional numbers for the demo directory.
                phone_index = len(people) + 1
                area_code = (202, 212)[phone_index // 100]
                phone = DEMO_HR_PHONE if username == DEMO_HR else f"+1{area_code}55501{phone_index % 100:02d}"
                user = User(
                    email=email,
                    username=username,
                    phone=phone,
                    phone_verified=username == DEMO_HR or rng.random() < 0.2,
                    department=department,
                    role=role,
                    date_joined=joined,
                )
                user.set_unusable_password()
                person = Person(user=user, mood=mood + rng.gauss(0, 0.7))

                # The demo employee starts without Telegram and push, so both can be connected live.
                if username != DEMO_EMPLOYEE:
                    channel_roll = rng.random()
                    if channel_roll < 0.35:
                        user.telegram_username = self._unique(f"{first.lower()}_{last.lower()}", telegram_names)
                        # Negative ids never match a real private chat.
                        user.telegram_chat_id = -(1000 + len(people))
                        person.telegram_since = max(joined + timedelta(days=1), self._days_ago(rng.uniform(5, 300)))
                        user.telegram_verified_at = person.telegram_since
                    elif channel_roll < 0.43:
                        user.telegram_username = self._unique(f"{first.lower()}{rng.randint(10, 99)}", telegram_names)
                    if rng.random() < 0.66:
                        person.push_since = max(joined + timedelta(days=1), self._days_ago(220 * rng.random() ** 1.4))
                people.append(person)

        User.objects.bulk_create([person.user for person in people])
        leavers = rng.sample([person for person in people if person.user.username not in fixed_usernames], 3)
        for person in leavers:
            person.left_at = self._days_ago(rng.uniform(20, 100), hour=18)
            person.push_since = None
            person.user.is_active = False
            person.user.save(update_fields=["is_active"])
        return people

    # Give the push users a browser subscription. The endpoints never resolve, so sending to them
    # fails at once without a network request.
    def _create_push_subscriptions(self, people: list[Person]) -> None:
        owners = [person for person in people if person.push_since is not None]
        subscriptions = PushSubscription.objects.bulk_create([
            PushSubscription(
                user=person.user,
                endpoint=f"https://push.invalid/demo/{uuid.uuid4().hex}",
                p256dh="demo",
                auth="demo",
                user_agent=self.rng.choice(USER_AGENTS),
            )
            for person in owners
        ])
        for subscription, person in zip(subscriptions, owners):
            subscription.created_at = person.push_since
        PushSubscription.objects.bulk_update(subscriptions, ["created_at"])

    # Surveys

    def _survey(
        self,
        author: User,
        title: str,
        structure: list[dict[str, Any]],
        *,
        status: str,
        description: str = "",
        mode: str = SurveyMode.ANONYMOUS,
        audience: list[Department] | None = None,
        published: datetime | None = None,
        starts: datetime | None = None,
        days: int = 7,
    ) -> Survey:
        survey = surveys.create_survey(author, title=title, description=description, mode=mode)
        surveys.save_structure(survey, structure)
        survey.audience_all = not audience
        survey.status = status
        survey.published_at = published
        survey.starts_at = starts
        begin = starts or published
        survey.ends_at = begin + timedelta(days=days) if begin else None
        survey.closed_at = survey.ends_at if status == SurveyStatus.CLOSED else None
        survey.save()
        if audience:
            survey.audience_departments.set(audience)
        Survey.objects.filter(pk=survey.pk).update(created_at=(published or self.now) - timedelta(days=2))
        return survey

    # Create every demo survey; return the number of surveys and of responses.
    def _create_surveys(self, people: list[Person], departments: dict[str, tuple[Department, int, float]]) -> tuple[int, int]:
        hr = next(person.user for person in people if person.user.username == DEMO_HR)
        hr2 = next(person.user for person in people if person.user.username == DEMO_HR_COLLEAGUE)
        demo = next(person.user.id for person in people if person.user.username == DEMO_EMPLOYEE)
        division = {department.parent.name: department.parent for department, _, _ in departments.values()}
        title, description, enps = surveys.TEMPLATES["enps"]
        created = []
        responses = 0

        # Half a year of monthly eNPS surveys.
        for index, (mood, completion) in enumerate(ENPS_MONTHS):
            published = self._days_ago(172 - index * 30)
            survey = self._survey(
                hr,
                f"{title} · {MONTHS[published.month - 1]} {published.year}",
                enps,
                description=description,
                status=SurveyStatus.CLOSED,
                published=published,
            )
            responses += self._run(survey, enps, people, completion, mood, done={demo})
            created.append(survey)

        # Surveys of one division, anonymous and identified.
        production = self._survey(
            hr2,
            "Working Conditions on the Production Floor",
            PRODUCTION_STRUCTURE,
            description="A survey for manufacturing, warehouse, and quality teams about obstacles at work.",
            status=SurveyStatus.CLOSED,
            audience=[division["Manufacturing"]],
            published=self._days_ago(66),
            days=10,
        )
        training = self._survey(
            hr2,
            "Workplace Safety Training",
            TRAINING_STRUCTURE,
            description="HR uses identified responses to arrange follow-up training.",
            mode=SurveyMode.IDENTIFIED,
            status=SurveyStatus.CLOSED,
            published=self._days_ago(38),
        )
        responses += self._run(
            production, PRODUCTION_STRUCTURE, people, 0.68, -0.3, departments=production.audience_departments.all()
        )
        responses += self._run(training, TRAINING_STRUCTURE, people, 0.74, 0.2, done={demo})

        # Running surveys: the demo employee still has both of them to take.
        weekly = self._survey(
            hr,
            "Weekly Pulse: Workload and Wellbeing",
            WEEKLY_STRUCTURE,
            description="Four short questions about the past week.",
            status=SurveyStatus.ACTIVE,
            published=self._days_ago(2),
        )
        tools = self._survey(
            hr2,
            "Workplace Tools and IT Support",
            TOOLS_STRUCTURE,
            description="IT can follow up on identified responses to find out what people need.",
            mode=SurveyMode.IDENTIFIED,
            status=SurveyStatus.ACTIVE,
            audience=[division["IT"]],
            published=self._days_ago(1),
        )
        responses += self._run(weekly, WEEKLY_STRUCTURE, people, 0.5, 0.0, pending={demo})
        responses += self._run(
            tools, TOOLS_STRUCTURE, people, 0.45, 0.4, departments=tools.audience_departments.all(), pending={demo}
        )

        # The next eNPS survey waits for its start; two drafts wait for publishing.
        start = self._days_ago(-8)
        scheduled = self._survey(
            hr,
            f"{title} · {MONTHS[start.month - 1]} {start.year}",
            enps,
            description=description,
            status=SurveyStatus.SCHEDULED,
            published=self._days_ago(1),
            starts=start,
        )
        onboarding = self._survey(
            hr2,
            "New Hire Onboarding",
            ONBOARDING_STRUCTURE,
            description="For employees who joined in the past three months.",
            mode=SurveyMode.IDENTIFIED,
            status=SurveyStatus.DRAFT,
        )
        party = self._survey(hr, "Year-End Event Preferences", PARTY_STRUCTURE, status=SurveyStatus.DRAFT)
        created += [production, training, weekly, tools, scheduled, onboarding, party]
        return len(created), responses

    # Invite the audience of a published survey and play the notification cascade and the answers
    # of every participant. Return the number of responses.
    def _run(
        self,
        survey: Survey,
        structure: list[dict[str, Any]],
        people: list[Person],
        completion: float,
        mood: float,
        *,
        departments: Iterable[Department] | None = None,
        done: set[int] = frozenset(),
        pending: set[int] = frozenset(),
    ) -> int:
        rng = self.rng
        published = survey.published_at
        end = min(survey.ends_at, self.now)
        step = timedelta(minutes=survey.cascade_delay_minutes)
        allowed = None
        if departments is not None:
            allowed = set()
            for department in departments:
                allowed |= department.subtree_ids()

        nodes = surveys.build_nodes(survey)
        questions = {}
        for question, item in zip(survey.questions.order_by("order").prefetch_related("options"), structure, strict=True):
            questions[str(question.id)] = (question, item["key"])
        rows = []
        for person in people:
            user = person.user
            if not person.employed(published) or (allowed is not None and user.department_id not in allowed):
                continue

            channels = person.channels(published)
            sent_at = [published + step * index + timedelta(minutes=rng.randint(1, 4)) for index in range(len(channels))]
            completes = user.id in done or (user.id not in pending and rng.random() < completion + (0.08 if channels[0] == Channel.PUSH else -0.06))
            clicked_at, clicked_index = None, None
            if user.id not in pending and (completes or rng.random() < 0.06):
                for index, channel in enumerate(channels):
                    chance, low, high = REACTIONS[channel]
                    if index == len(channels) - 1 or rng.random() < chance:
                        clicked_index = index
                        clicked_at = sent_at[index] + timedelta(minutes=math.exp(rng.uniform(math.log(low), math.log(high))))
                        break
                if clicked_at >= end - timedelta(minutes=10):
                    clicked_at, clicked_index = None, None
            completed_at = clicked_at + timedelta(minutes=rng.randint(2, 9)) if clicked_at and completes else None
            rows.append((person, channels, sent_at, clicked_index, clicked_at, completed_at))

        participations = SurveyParticipation.objects.bulk_create([
            SurveyParticipation(
                survey=survey,
                user=person.user,
                department=person.user.department,
                opened_at=clicked_at,
                completed_at=completed_at,
                completed_channel=channels[clicked_index] if completed_at else "",
            )
            for person, channels, _, clicked_index, clicked_at, completed_at in rows
        ])
        dispatches = NotificationDispatch.objects.bulk_create([
            NotificationDispatch(
                participation=participation,
                status=DispatchStatus.DONE if row[4] else DispatchStatus.EXHAUSTED,
                step_index=len(row[1]),
            )
            for participation, row in zip(participations, rows)
        ])

        attempts, times = [], []
        survey_responses, answers = [], []
        for dispatch, (person, channels, sent_at, clicked_index, clicked_at, completed_at) in zip(dispatches, rows):
            for index, channel in enumerate(channels):
                if clicked_at is not None and sent_at[index] > clicked_at:
                    break
                attempts.append(NotificationAttempt(
                    dispatch=dispatch,
                    channel=channel,
                    status=AttemptStatus.SENT,
                    clicked_at=clicked_at if index == clicked_index else None,
                ))
                times.append(sent_at[index])

            if completed_at is None:
                continue
            response = SurveyResponse(
                survey=survey,
                user=person.user if survey.mode == SurveyMode.IDENTIFIED else None,
                department=person.user.department,
                submitted_on=timezone.localdate(completed_at),
                submitted_at=completed_at if survey.mode == SurveyMode.IDENTIFIED else None,
            )
            survey_responses.append(response)
            score = max(0, min(10, round(rng.gauss(7.6 + mood + person.mood, 1.6))))
            answers += [
                Answer(response=response, question=questions[key][0], **values)
                for key, values in self._walk(nodes, questions, score).items()
            ]

        NotificationAttempt.objects.bulk_create(attempts)
        for attempt, moment in zip(attempts, times):
            attempt.created_at = moment
        NotificationAttempt.objects.bulk_update(attempts, ["created_at"])
        SurveyResponse.objects.bulk_create(survey_responses)
        Answer.objects.bulk_create(answers)
        return len(survey_responses)

    # Walk the branching path with answers that follow the score from 0 to 10; return the stored
    # values of every answered question.
    def _walk(
        self, nodes: list[surveys.QuestionNode], questions: dict[str, tuple[Question, str]], score: int
    ) -> dict[str, dict[str, Any]]:
        positions = {node.key: index for index, node in enumerate(nodes)}
        stored: dict[str, dict[str, Any]] = {}
        index: int | None = 0 if nodes else None
        while index is not None:
            node = nodes[index]
            question, key = questions[node.key]
            values = self._answer(question, key, score)
            answer = {
                "options": [str(option) for option in values["selected_options"]],
                "number": values["number"],
                "text": values["text"],
            }
            if values["selected_options"] or values["number"] is not None or values["text"]:
                stored[node.key] = values
            target = surveys.next_key(nodes, index, answer)
            index = positions.get(target) if target is not None else None
        return stored

    # Return one answer. Options of single choice questions go from the best to the worst answer.
    def _answer(self, question: Question, key: str, score: int) -> dict[str, Any]:
        rng = self.rng
        mood = score / 10
        values: dict[str, Any] = {"selected_options": [], "number": None, "text": ""}
        options = [option.id for option in question.options.all()]

        if question.kind == QuestionKind.ENPS:
            values["number"] = score
        elif question.kind == QuestionKind.SCALE:
            if key in REVERSED_SCALES:
                mood = 1 - mood
            value = round(question.scale_min + mood * (question.scale_max - question.scale_min) + rng.gauss(0, 0.6))
            values["number"] = max(question.scale_min, min(question.scale_max, value))
        elif question.kind == QuestionKind.SINGLE:
            position = round((1 - mood) * (len(options) - 1) + rng.gauss(0, 0.8))
            values["selected_options"] = [options[max(0, min(len(options) - 1, position))]]
        elif question.kind == QuestionKind.MULTIPLE:
            weights = [len(options) - position for position in range(len(options))]
            chosen: list[int] = []
            for _ in range(rng.choice([1, 1, 2, 2, 3])):
                chosen.append(rng.choices(options, weights=weights)[0])
            values["selected_options"] = sorted(set(chosen), key=options.index)
        else:
            pool = TEXT_ANSWERS.get(key)
            if pool and (question.is_required or rng.random() < 0.55):
                values["text"] = rng.choice(pool)
        return values

    # Feedback

    def _create_feedback(self, people: list[Person]) -> int:
        demo = next(person.user for person in people if person.user.username == DEMO_EMPLOYEE)
        authors = [person.user for person in people if person.user.is_active and person.user.role == UserRole.EMPLOYEE]
        for days_ago, category, text, anonymous, status, reply, mine in FEEDBACK:
            created = self._days_ago(days_ago, hour=self.rng.randint(9, 18))
            Feedback.objects.create(
                author=None if anonymous else demo if mine else self.rng.choice(authors),
                is_anonymous=anonymous,
                category=category,
                text=text,
                status=status,
                reply=reply,
                created_on=timezone.localdate(created),
                created_at=None if anonymous else created,
                replied_at=created + timedelta(days=1) if reply else None,
            )
        return len(FEEDBACK)
