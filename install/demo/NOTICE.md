# PATH demo course: credits and licences

The demo course ("How Memory Works: Learning That Sticks") is installed by
`bash install.sh --with-demo` or `./manage.sh demo install`, and removed with
`./manage.sh demo remove`. Its parts and their licences:

| Part | Files | Licence and credit |
|---|---|---|
| Lesson text, slide text and narration script, test questions | `course.json`, `lessons/*.md` | Written for PATH; part of PATH, under the project's licence (AGPL-3.0-or-later, see `LICENSE`). |
| Hermann Ebbinghaus, *Memory: A Contribution to Experimental Psychology* (1885), chapters VII and VIII | `sources/ebbinghaus-1885-ch7-forgetting.txt`, `sources/ebbinghaus-1885-ch8-repetition.txt` | **Public domain.** English translation by Henry A. Ruger and Clara E. Bussenius (Teachers College, Columbia University, 1913). Transcription from *Classics in the History of Psychology*, developed by Christopher D. Green, York University, Toronto (psychclassics.yorku.ca). Obvious transcription typos corrected. |
| William James, *Talks to Teachers on Psychology* (1899), chapter XII "Memory" | `sources/james-1899-talks-to-teachers-memory.txt` | **Public domain.** Text from Project Gutenberg eBook #16287; the Project Gutenberg header, footer and licence were removed, leaving the public-domain text. |
| William James, *The Principles of Psychology*, vol. 1 (1890), chapter XVI "Memory" (excerpt: "The Conditions of Goodness in Memory" and "Forgetting") | `sources/james-1890-principles-memory.txt` | **Public domain.** Text from Project Gutenberg eBook #57628; the Project Gutenberg header, footer and licence were removed, leaving the public-domain text. |
| Narration of the lesson 1 slide deck | built on the target machine, not shipped | Spoken by the Piper voice **`en_GB-cori-medium`**, **CC BY 4.0**: built from the Hi-Fi TTS dataset (NVIDIA), reader Cori Samuel; trained and published by the Piper project (rhasspy/piper-voices). The audio is generated at install time, so nothing here contains recorded speech. |

The sources are excerpts, not whole books: they are what the lessons quote and
what the AI Professor cites. Every quotation in the lessons appears word for word
in these files (checked by `backend/tests/test_demo.py`).
