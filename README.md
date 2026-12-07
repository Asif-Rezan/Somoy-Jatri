# Somoy Jatri — English Islamic history and hadith documentaries

Rebuilt from `Asif-Rezan/Rezan-After-Dark` at commit
`cfc864f8265a4cdde2c34e6343c4c8ef800e295e`. The previous Bangla package, voice
experiments and workflows are replaced. The reference repository is unchanged.

The reference's CPU production structure is retained: one twenty-chapter outline,
four batches of five English narrations, measured 15–20 minute duration with bounded
corrections, word-timed English captions, a new image every ten seconds, twenty
image workers, 1080p rendering, thumbnails, public YouTube upload verification,
and private Drive checkpoints with upload-only recovery and verified cleanup.

## Content

`islamic_topics.json` contains eleven source packets, including Persian qanats, Oman aflaj, Samarkand’s observatory, Sana’a tower houses and Fez, alongside Abbasid Samarra, Historic
Cairo, Abbasid Baghdad, intentions, good speech and neighbors, and concern for
others. History packets cite UNESCO or The Metropolitan Museum of Art. Hadith
packets use specific Sahih al-Bukhari report references on Sunnah.com. Each chapter
must retain valid claim identifiers; sources and report references appear in the
description. Expand the catalog by adding sourced claims and the same source schema.

Scripts use objective English educational narration. They must distinguish
reported teachings from explicitly labelled reflection or modern examples. They
must not invent religious quotations, hadith, narrator chains, authenticity grades,
miracles, dates or personal religious rulings. Hadith meanings are paraphrased,
not presented as exact translations. A model-based evidence review rejects
unsupported drafts before narration and runs again after duration revisions.
This is a same-model consistency check, not independent scholarly verification.

Visuals use objects, landscapes and empty architecture. They do not depict people,
prophets, companions, angels or divine figures. Reconstructions are illustrative,
not documentary evidence of a specific scene. Metadata uses Education category 27.

## Models and pacing

- Text: `Qwen/Qwen3-4B-Instruct-2507`, pinned Q4_K_M conversion, local CPU,
  SHA-256 verified by `story_cpu.py`; no text API key.
- English voice: the reference's Kokoro `am_michael`, speed `0.82`, pitch `-2`
  semitones with duration-preserving processing. No voice or emotion switching.
- Images: `segmind/SSD-1B`, CPU, 1024×576, 16 steps, safety checker retained.
- Alignment: Faster-Whisper `base.en`, measured English word timestamps.
- Background score: the reference's free Magenta MusicRNN engine, restrained
  synthesized documentary bed with narration ducking. Sparse outputs retry up to
  five times; no silence or loop is substituted for failed generation.

These models run without paid inference APIs. GitHub Actions runtime/storage and
Google service quotas still apply. No paid service is configured.

## Somoy Jatri account setup

Use only this repository's existing Somoy Jatri credentials:
`YOUTUBE_TOKEN_JSON`, `DRIVE_TOKEN_JSON`, and `DRIVE_FOLDER_ID`.
The expected YouTube channel is `UCoqbUdZG8anRCCW9eK4snZA`; upload checks reject
another channel. Drive must be owner-only and carry the existing
`somoy_jatri_root=v1` folder marker. Never copy Rezan-After-Dark's channel identity,
OAuth tokens or storage folder. `setup_drive_folder.py` can create a correctly
marked dedicated folder if needed. No credentials are stored in source control.

Run **Google OAuth check** to verify the existing credentials. The daily workflow
is `.github/workflows/daily-upload.yml`, with public uploads and the reference's
00:00 Asia/Dhaka daily start. A manual dispatch can start a fresh episode; the
`cleanup_run` input only verifies/cleans an already completed run. Old Bangla or
fictional-story checkpoints are incompatible: start a fresh English Islamic run.
Do not rerun an old workflow revision expecting this implementation.

## Checks

Use Python 3.12 and FFmpeg with libx264/libass, plus espeak-ng for Kokoro:

```sh
pip install -r requirements.txt
python -m unittest -v
node --test test_music_retry.cjs
```

`requirements-story.txt` supplies the reference's pinned Linux CPU Qwen wheel.
`requirements-cpu.txt` supplies its pinned Kokoro/tokenizer/image stack.
The **Qwen CPU script generation check** and **Kokoro CPU narration check**
exercise real model downloads and generation without publishing or Google
credentials. **Cloud component checks** runs the offline suite on pull requests.
`sample-story.json` is an explicitly labelled technical fixture; daily generation
creates fresh sourced scripts instead of publishing that fixture.

See `docs/error-recovery.md` for the retained Drive/shard recovery process.

New uploads publish publicly and must pass visibility, HD, channel, thumbnail and metadata checks before media cleanup. Existing private runs retain their recorded visibility.

The background score uses mellow sustained pads and a gentle low-register melody, without piano, plucked-key melodies or vocals. Packaging uses distinct title/thumbnail candidates, prominent subject keywords, readable gold/emerald hooks and source-linked descriptions without production-tool details.

Thumbnails omit channel branding and use a specific, evidence-supported curiosity question that the episode answers.

Ambient scores render at 48 kHz with slow pad swells and diffuse stereo space. Each new video receives fresh melody and arrangement seeds, varying tempo, key, phrasing and stereo placement within the same historical exploration style. Saved seeds reproduce the arrangement during recovery.

The soft ambient arrangement uses a restrained low-register pentatonic melody and rounded sustained pads, without piercing flute doubling, noisy strings or percussion attacks. It keeps lower mastering peaks and smooth high-frequency roll-off.

Daily generation validates the full test suite under production content settings before downloading models. A validated generated story is immediately checkpointed in the run’s private Drive state and reused on a retry of that run. Invalid checkpoints still fail validation; upload ambiguity still requires reconciliation to avoid duplicates.

Run `41135792871` finished writing its narration but failed because all three
packaging titles missed the exact subject/length rules. Its third repair reused
a cached invalid response. Title schemas now require the exact subject prefix
and enforce the 35–75-character budget inside the decoding pattern itself.
Mechanical title failures can recover from the curated topic question (or a
neutral subject-and-context title) without rewriting any narration. Sensational
titles, invalid hooks, forbidden visuals and unsafe descriptions still undergo
the existing rejection checks. Repair attempts carry distinct identifiers so
an unchanged failed response cannot be replayed from the same cache key.
Regression coverage checks every catalog topic, preserved narration, bounded
retries and cached invalid metadata. A later run `41242672827` already completed
successfully; this fix is for subsequent runs and does not trigger another upload.

Outline chapters own independent schemas, including their claim references. Regression tests validate all topic-enriched schemas and every generated-stage schema, and Qwen readiness checks production outline schemas before loading the model. Invalid-schema errors identify the failing schema path instead of hiding the cause behind a generic exception type.


Topic selection excludes the last ten subjects when possible, favors a different
content pillar from the last two episodes, and falls back to the least recently
used subject when the catalog is exhausted. Investigation questions drive the
opening and payoff, with sourced clues and explicit limits instead of invented
hidden chambers or conspiracies. Shot prompts alternate material details, objects,
interiors, landscapes and site views; subjects lead the prompt before style rules.

Thumbnails are generated as complete artwork with the exact short hook included
in the image prompt. The thumbnail path permits generated lettering; ordinary
video images still exclude text. Export only resizes and compresses the generated
image, without adding text, gradients or branding afterward. SSD-1B remains the
free CPU default and does not guarantee correct spelling or high CTR. Review real
outputs for lettering quality; SEO metadata is subject-specific, not a guarantee
of search traffic. Existing checkpointed scripts keep their topic until a fresh run.

## AI-generated Islamic episodes

Production calls the local AI model to propose a new subject, question and source URLs for every episode. `dynamic_topics.py` retrieves approved HTTPS publishers, extracts evidence, verifies exact evidence excerpts and reviews the generated claims before script generation. The AI generates the topic, script, title, description, tags and thumbnail concept/question. Typography is rendered deterministically for readability. The JSON catalog is retained only for legacy tests and fixtures; it does not select production topics.

Full publication history is checked before rendering and upload. Keep Drive history and upload receipts. Four unsuccessful research attempts fail the run visibly without publishing unsupported content or reusing an old topic. Research retains accepted claims and excludes their evidence IDs from later batches and constrained model output. Duplicate/invalid replies receive bounded retries with progress counters; no-progress extraction stops after three calls. Failed subjects are excluded from subsequent proposals in the same run. Packaging is generated separately. Metadata corrections include an attempt number to prevent reuse of a cached invalid response. Transient source network errors receive bounded retries; missing or unapproved pages are rejected. Research checkpoints preserve a verified topic when the same run resumes. AI-generated metadata that fails validation is regenerated rather than replaced with curated title or description text.

Run a real, non-publishing source/model integration check with `python research_check.py --output /tmp/somoy-research-check` after installing requirements.txt and requirements-story.txt. This exercises fresh AI topic proposals, live HTTPS sources, evidence extraction, metadata recovery and evidence review. Use a new output folder for a fresh check; existing folders reuse successful schema-valid responses.

Quran.com numeric references are resolved to the publisher’s public translation API (`api.quran.com/api/v4/quran/translations/20`) with chapter and verse-key fields. HTML chapter pages can expose only an initial verse in server-rendered content. The AI selects unused source excerpt IDs without the speculative search seed or prior model prose. Claim text is copied exactly from the fetched selected excerpts, so paraphrase errors cannot enter the factual evidence packet. The AI generates and separately audits original narration later. The final AI subject is chosen from the extracted claims and exact evidence after extraction, and citations retain the actual API URL. Source reading excludes page navigation/footer and repeated Arabic display variants from the English evidence budget. API reference: https://api-docs.quran.foundation/docs/content_apis_versioned/4.0.0/translation/

For an additional full text-stage integration check, run `python research_check.py --output /tmp/somoy-research-check --story`; it generates and validates all twenty chapters and packaging without rendering or publishing.

Generation recovery 2026-12-07: If both whole-chapter source repairs fail, one bounded claim-linked sentence repair builds eight source-attributed paraphrases using allowed claim IDs and measured word limits. That candidate and the whole chapter batch must still pass the existing source audit. No evidence validation is disabled, and no unsupported fallback is published.
