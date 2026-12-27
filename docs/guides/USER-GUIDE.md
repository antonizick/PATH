# PATH user guide

How to learn with PATH, and, for the person who runs it, how to look after it. The screens are named as they appear in the top bar: **Home, Dashboard, Curriculum, Sources, Learn, Tests, Review, Tutor**, plus **Admin** for admins and **Settings** from your account.

**Contents:** [First steps](#first-steps) · [How PATH teaches](#how-path-teaches) · [Designing a course](#designing-a-course) · [Sources](#sources) · [Learn: lessons and slide decks](#learn-lessons-and-slide-decks) · [The Tutor](#the-tutor) · [Tests](#tests) · [Review](#review) · [Dashboard](#dashboard) · [Taking your material with you](#taking-your-material-with-you) · [Your account](#your-account) · [Themes and accessibility](#themes-and-accessibility) · [For admins](#for-admins) · [When an answer looks too sure](#when-an-answer-looks-too-sure)

## First steps

### 1. Sign in

Open the address the installer printed at the end (for an install on this computer, `http://localhost:8111`) and sign in with the admin email and password you gave it. On a server installed by IP address, your browser warns about the certificate the first time; accept it once. The sign-in page has no "Forgot password?" link, because PATH sends no email. If you cannot sign in, see [Passwords and account recovery](ACCOUNTS.md).

### 2. If PATH says it "cannot think yet"

Admins see a bar at the top of every page when PATH's AI is not ready: you chose **Decide later** for the AI question, a model is not downloaded yet, or the provider cannot be reached. It names the problem and links to **Admin → Model Router**, where you pick a provider and models (the suggestion for this machine's GPU is marked). After changing something, press **Check again**. Hiding the bar hides it until your next visit; it comes back while the problem remains.

Everything already built keeps working without AI: lessons, slide decks, tests and reviews. New lessons, new tests, the Tutor and the Curriculum Designer need it.

### 3. Try the demo course

If you said yes to the demo course while installing (the default), the **Learn** screen opens on *How Memory Works: Learning That Sticks* at lesson 1. Press **▶ Slides** to hear PATH teach: a short narrated slide deck, spoken by the built-in Piper voice, with no internet needed.

The demo has three lessons (the forgetting curve, retrieval practice, spacing), a five-question test on the **Tests** screen under **Ready to take**, and three topics waiting on the **Review** screen. Taking the test adds every topic you answered to your review schedule.

From a terminal in the PATH folder:

| Command | What it does |
|---|---|
| `./manage.sh demo install` | Adds the demo course to the first admin account (or `--email you@example.com`). Safe to run again: it finishes anything an earlier run could not, such as preparing the sources for the Tutor once AI is set up. |
| `./manage.sh demo status` | Says whether the demo is installed and how far. |
| `./manage.sh demo remove` | Deletes the demo course and everything it made (lessons, deck files, test, reviews). Other courses are not touched. |

The demo's sources are public-domain texts by Hermann Ebbinghaus and William James; credits are in `install/demo/NOTICE.md`.

### 4. Make your own course

Open **Curriculum** and tell PATH what you want to learn ([details below](#designing-a-course)). Then, on **Learn**, press **Compile Lessons**: PATH writes each lesson from your sources and can build a narrated slide deck for any of them.

### 5. Invite someone

Once AI is ready, admins see a hint to invite others. **Admin → Invites** makes a single-use link that expires; send it to the person, who uses it to create an account. Nobody can register otherwise.

## How PATH teaches

The first time you sign in, a short conversation (**Let's tailor PATH to you**) builds your **Learning Profile**: what you want, how you like to learn, how much time you have. The Professor and every test adapt to it. You can see it, or redo the conversation, in **Settings → Learning Profile → Restart Onboarding**.

PATH is built on a few well-tested ideas from learning science: asking rather than telling (Socratic questioning), retrieving what you learned instead of re-reading it, spacing reviews over days, and moving on once you have mastered an objective (80 to 90 percent). You do not need to know any of this to use it; it is why the Tutor asks questions back, and why Review shows you topics again just before you would forget them.

## Designing a course

**Curriculum** opens the **Curriculum Designer**, a conversation that turns what you want to learn into a course plan.

1. **Name the subject and press Start designing,** then say what you are after: your goal, what you know already and how deep you want to go. Or think out loud: it helps you work it out. The **Design readiness** chips (goal, level, scope and so on) tick as each becomes clear. They are guidance: you can build at any time.
2. **Attach material** you want the course built from: PDFs, Word, PowerPoint, Excel, text and Markdown files, or web addresses. Each is read, summarised and indexed, and the course cites it.
3. **Research the web** (optional). Type a topic into *Research the web for credible sources…* and press **Research**, or accept the research the designer proposes when it spots a gap (**Research this** or **Skip**). PATH fetches candidate pages, scores how credible each is, keeps the ones above the bar and tells you how many it dropped.
4. **Build.** Press **Build curriculum →** (or **Build from N source(s) →** when material is attached). You get modules and lessons, each lesson with objectives and the sources it draws on. Change anything in the outline, then **Save & start learning →**.

Your design conversations are kept in the list on the left; open one to continue it, or press **Start a new design**. To change a saved course later, choose it on **Learn** and press **Edit**.

**Already have a syllabus?** Drop the course outline (PDF, DOCX, Markdown…) on **Replicate a syllabus**: PATH mirrors its structure exactly and fills the lessons in by research.

## Sources

**Sources** (*Knowledge Sources*) is your library: every document, web page and research result you have added, for all your courses. Upload files (PDF, DOCX, PPTX, XLSX, TXT, MD), paste web addresses, or research a topic. Each source shows its status while it is read and indexed; **retry** a failed one, open it to read the extracted text, or delete it with ×.

Sources are what make the Tutor and tests specific to *your* material: an answer with `[1]` cites the first source shown under it. Large uploads continue in the background; you can keep working.

## Learn: lessons and slide decks

**Learn** shows one course at a time: choose it at the top. The lesson list is on the left, the lesson on the right.

- **Compile Lessons** writes every lesson from the course's sources, in the background. Tick **Auto research** first if PATH may look for extra sources where the course has gaps. Each lesson can be read, edited (**✎ Edit**, with images you insert) and rewritten (**↻ Regenerate**, optionally with instructions such as "more examples"). PATH asks before regenerating a lesson you edited by hand.
- **Mark complete** tracks your progress through the course.
- **Ask Professor** opens the Tutor beside the lesson, already knowing which lesson you are reading.
- **Read** reads the lesson aloud with your browser's own voice: click a paragraph (**Click·Read**) or the whole lesson (**Read·All**), at the speed you choose.
- **Slide decks.** **+ Slides** builds a narrated slide deck of the lesson: slides that follow its sections, spoken by the voice chosen under **Presentations → Voice**, with pictures on about a third of the slides: a two-tone backdrop in the deck's colours behind short slides, a framed picture beside the text of fuller ones. The pictures are Creative Commons photos from Wikimedia Commons and Openverse, chosen to fit what each slide says and credited on the slide (photographer and licence) and in the deck's `images/credits.json`. An administrator can turn pictures off with `LESSON_IMAGES_ENABLED=false` in `.env`. Each slide takes the shape of its idea: a list, cards, a comparison, numbered steps, a definition, a single statement, a quote, figures, a timeline, code, a short explanation beside its key points, a highlighted key idea, a loop of stages, a stack of levels, a two-by-two grid, or a worked example (problem, working, result). Repeats of a layout alternate between two looks, and theme-coloured line icons mark cards, steps and stages. A very full slide is shown slightly smaller so it fits the screen. Press **▶ Slides** to play it; it runs in your browser with no internet. A deck is built once and kept, so playing it again costs nothing. If you change the lesson later, the deck says it predates the current text; rebuild it when you like.
- **Export Video** renders the course's decks into one narrated video (MP4), and **Export Slides** downloads the decks as a self-contained ZIP that plays offline anywhere. Tick decks in the lesson list first to export only those.

Building decks and videos counts against your weekly budget ([below](#budgets-and-quotas)). **Voice** (under **Presentations**) starts on **Settings default**, the voice the admin chose in Admin → Narration (Piper, or a premium voice); a deck built with it follows that setting at the time you build. The list also offers every Piper voice installed on this server and each premium voice the admin has set up, so you can pick one for your own decks; PATH remembers your pick. Premium voices count against the site's daily spending limit, and Piper speaks the rest once it is reached ([NARRATION.md](NARRATION.md)).

## The Tutor

**Tutor** is the AI Professor: a one-to-one conversation about anything in your courses, or **General tutoring** about anything at all. Choose a course in the first menu to ground the conversation in its sources (**Ask Professor** on a lesson does this for you).

- **Style** (the second menu): **direct** (the default: the answer first, then why), **socratic** (it draws the answer out of you with one pointed question at a time, and only tells you when you are stuck or ask), **encouraging**, **rigorous** or **playful**.
- It answers from your sources and cites them with numbers, `[1]`, listed under the answer. When nothing in your sources fits, it says so instead of making things up, and flags uncertainty ("I'm not entirely confident here…").
- It streams its answer as it writes. With local models the first reply can take a few seconds while the model loads; the line under the conversation names the model in use.

A small local model sometimes answers without citations. PATH then lists the passages it retrieved under the answer, labelled as such, so you can still check them.

## Tests

**Tests** (*Adaptive Testing*) makes tests from your courses or from any topic.

- **Standard:** choose **Multiple Choice**, **Short Answer** or **Essay**, a course (or a module or lesson in it), or type a topic, and generate. Multiple choice is graded instantly, with an explanation for each answer. Short answers and essays are graded by the AI against a model answer and a rubric, with a breakdown.
- **Document RAG:** questions from one of your sources, quoting it.
- **CSV Import:** turn a CSV file of questions and answers into a test (PATH can generate the wrong answers for multiple choice).
- Tests not taken yet are listed under **Ready to take**. After a test: **Retake** (the same questions), **Scramble** (the same questions in a new order with shuffled choices) or **Regenerate** (new questions on the same topic). Every attempt is kept. **Export** saves a test or a blank exam as Markdown or PDF.

Your results build a **mastery profile** per objective (Dashboard, *Mastery by topic*), and every objective you answered joins your review schedule.

## Review

**Review** (*Spaced Review*) brings back each objective when you are about to forget it, using the FSRS-5 scheduling method. The overview shows what is **Due now**, **Due today** and **Due this week**, by course.

Press **Study N due cards** (or **Study N due** beside one course; **Study now** on the Dashboard does the same). A card that came from a multiple-choice question asks it again: pick an answer and **Submit answer**, and PATH grades it, shows when the card comes back and offers the explanation. Any other card shows the objective: answer it in your head or on paper, then rate how it went: **Again**, **Hard**, **Good** or **Easy**. Either way the result sets when you see the card next, from minutes for a miss to weeks or months for an easy one. **Interleave topics** mixes courses in one session, which helps long-term memory. **End session** at any time; nothing is lost. "All caught up" means come back tomorrow.

## Dashboard

**Dashboard** is your overview: your curricula (open, edit, delete, **Import**), recent tests and scores, the score trend, mastery by topic and by Bloom's level, your review statistics (retention rate, due cards, stability), and how much of your storage you use. Deleting a curriculum deletes its lessons, tests and progress, and asks first.

## Taking your material with you

On **Learn**, with a curriculum open:

- **Export MD** and **Export PDF** save the course (outline and compiled lessons) as Markdown or a PDF.
- **Export Anki** downloads a deck (`.apkg`) of that curriculum's test questions. Open it in Anki (File → Import). Each card shows the question; the back has the answer and explanation, the objective, and the titles of the curriculum's sources. Questions that repeat across retakes become one card, and importing a newer export updates the cards instead of duplicating them. Anki schedules the cards itself; PATH's own review schedule stays in PATH. Generate a test first: a curriculum with no test questions has nothing to export.
- **Export JSON** downloads a copy that PATH can read back. Tick **with my progress** to include your review cards and test results. The file holds the outline, the compiled lessons, the test questions and a list of the sources (titles and addresses only, never their text or your uploads), so you can hand it to someone else.
- **Import** (Dashboard → *Your curricula* → **Import**) creates a new draft curriculum from such a file. It is yours, and nothing you already have changes. The lessons arrive written; narrated decks do not, so build them again. Add the listed sources again under **Sources** if you want the Professor to cite them. A file from a different PATH version, or a damaged one, is refused with the reason.
- **Export Video** and **Export Slides** are described under [Learn](#learn-lessons-and-slide-decks).

To keep *everything* (all users, courses, decks and settings), the admin makes a backup: [BACKUP.md](BACKUP.md).

## Your account

**Settings** (*Account Settings*):

- **Password:** change it with your current one. If you have forgotten it, ask your admin for a reset link (PATH sends no email). Admins who forgot their own password: [ACCOUNTS.md](ACCOUNTS.md).
- **Two-Factor Authentication:** scan the QR code with an authenticator app (Google Authenticator, Authy, Microsoft Authenticator or any TOTP app), enter the 6-digit code, and from then on sign-in asks for a code too. If you lose the phone, your admin can clear it (`./manage.sh user clear-mfa EMAIL`).
- **Learning Profile:** what PATH knows about how you learn; **Restart Onboarding** to redo it.
- **Appearance:** theme and Visibility Boost ([below](#themes-and-accessibility)).

Your session lasts 48 hours, then you sign in again.

## Themes and accessibility

### Light, dark or follow my computer
Use the button in the top bar (it cycles **Dark → Light → System**) or **Settings → Appearance**. *System* follows your operating system's light or dark setting and changes with it. The choice is saved to your account, so it follows you to another browser; the sign-in page uses whatever you last chose on that browser.

### Visibility Boost
**Settings → Appearance → Visibility Boost** makes everything easier to see: larger text, maximum contrast, stronger borders, underlined links, a thicker focus ring and no animation. It works with any theme and is saved the same way. If your computer is set to reduce motion, PATH already honours that without the boost.

### Keyboard and screen readers
- Press **Tab** once on any page to reach **Skip to main content**; **Enter** jumps past the navigation.
- Every control is reachable with Tab and works with Enter or Space. Dialogs keep focus inside until you close them with **Esc** or their buttons, then return you to where you were.
- Conversation lists (Tutor, Curriculum Designer) are announced as they stream, so a screen reader reads the answer as it arrives.
- PATH is checked automatically against WCAG 2.2 AA (colour contrast, labels, names, focus) in both themes. If something is hard to use, please tell us what and where.

## For admins

The first account is an admin. **Admin** (top right) has these tabs; the commands mentioned run in a terminal in the PATH folder.

### Users and invites
- **Users:** every account with its role, status, MFA, storage and AI budget. Make someone an admin, disable or re-enable an account, give one person a different storage quota or AI budget, reset a password, correct someone's email (✎; it signs them out and keeps everything else, see [Change someone's email](ACCOUNTS.md#change-someones-email)).
- **Invites:** make a single-use invite link with an expiry and copy it at once (it is not shown again); see which were used. From a terminal: `./manage.sh invite create --hours 72` and `./manage.sh invite list`.
- Locked out yourself, or a user lost their phone? [Passwords and account recovery](ACCOUNTS.md) walks through each case (`./manage.sh user reset-password | clear-mfa | create-admin | change-email | disable | delete | list`).

### The AI: Model Router
**Admin → Model Router** decides which AI does what. PATH has three *lanes*:

| Lane | Does |
|---|---|
| **Professor** | The Tutor, lesson writing, course building from sources, essay grading |
| **Fast** | The designer conversation, test generation, short-answer grading, onboarding, research credibility checks |
| **Embed** | Indexes your sources for search |

Each lane picks a provider (Ollama, OpenRouter or another OpenAI-compatible server, AWS Bedrock) and a model. The model picker lists every capable model with its price and context size, marks **Best value** and **Best quality**, and estimates the cost per lesson, per tutor turn and per test. **Save & test** checks the choice with a real call. A field left empty uses the value from `.env`; a field you set wins. The hardware card shows which local model tier suits this machine.

On the **Embed** lane the picker marks a **Best value** and a **Best quality** model for each provider, and one line under the provider menu names the best across all of them. For the built-in CPU embedder and Ollama these were measured by PATH on a retrieval test (the Admin picker shows why); for OpenRouter, OpenAI and Bedrock they are marked **provisional** (chosen from published benchmarks, with the source and date shown). A model that is not on this machine yet is still listed, with the `ollama pull` command or "downloads on first use" and its size; PATH never downloads a model for you.

Changing the **embed** model is safe: sources move to the new model the first time each is searched. An optional re-index button does it all at once, which costs money on a hosted provider.

### Narration
The **Narration** section (on the Model Router tab) picks the voice for slide decks: one of eight Piper voices (each with its licence; download, audition, pace; **Hear this voice** plays at the pace on the slider even before you save, and premium samples have a **Sample pace** menu), or a premium voice through OpenRouter or ElevenLabs with its own key and daily spending cap. Today's premium spend is shown. The premium voice list has **Best value** and **Best quality** models, a **Recommended** shortlist, and Gender, Accent and Language filters; voices a vendor does not label are behind a switch. Details: [NARRATION.md](NARRATION.md).

### Budgets and quotas
Every account has a **weekly AI budget**, counted before any AI is called, so a runaway user or a leaked account cannot run up your bill:

| Budget (per user, per week) | Default |
|---|---|
| Curriculum builds | 2 |
| Slide-deck builds | 2 |
| Video builds | 2 |
| Test generations | 10 |
| Tutor and designer conversation turns | 100 |
| Storage | 8 GB |

**Admin → Budget Defaults** changes them for everyone who has no personal setting. **Admin → Users** gives one person their own (blank uses the default, 0 means unlimited). A user who reaches a limit sees a clear message. Budgets reset every Monday (00:00 UTC). **Admins are exempt**: the admin is taken to be the owner paying the bill, so give admin rights only to people you trust with it. The premium narration voice has its own daily cap. Set a spending limit at your AI provider too: PATH counts calls, not dollars.

### Backups
**Admin → Backups** shows the backup schedule, how many bundles are kept, the folder, and every bundle PATH has made. Backups themselves are made with `./manage.sh backup` and run weekly on their own. **Back up before big changes**, such as switching AI models or updating. Restore, update and moving to another machine are in [BACKUP.md](BACKUP.md).

### Settings, announcements and logs
- **Settings:** require two-factor sign-in for all admins, or for everyone. Users without it are guided through setup at their next sign-in.
- **Banner:** a message across the top of every page (maintenance tonight, for example). **New User Popup:** a welcome message shown to new accounts until they dismiss it.
- **Activity Log:** sign-ins, failed sign-ins, admin changes, budget events. **Curriculum Logs:** what happened while courses were built and compiled, for when something went wrong.
- **⟳ Restart Backend** restarts PATH's backend (everyone stays signed in).

### Keeping PATH healthy
- `./manage.sh health` checks the 20 things PATH needs and prints a fix for each failure ([TROUBLESHOOTING.md](TROUBLESHOOTING.md)).
- `./manage.sh update` updates to the newest release, with a backup first ([UPGRADING.md](UPGRADING.md)).
- `./manage.sh` alone opens a menu to start, stop, restart, see logs and change how PATH is reached.

## When an answer looks too sure

Free-text answers (short answer and essay) are graded by the Professor model. A small local model can miss a mistake: on the 8 GB setup it named both planted factual errors in about half of our checks. When such a model is grading, the result screen says so. Treat the grade as a guide and compare your answer with the model answer; a larger or hosted model (Admin → Model Router) is more reliable.
