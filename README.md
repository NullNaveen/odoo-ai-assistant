<div align="center">

<img src="odoo_ai_chatbot/static/description/icon.png" alt="AI Assistant icon" width="110"/>

# AI Assistant for Odoo

**Ask your database anything. Get answers, totals, and actions — with your own AI.**

[![Odoo](https://img.shields.io/badge/Odoo-20%20Community-714B67)](#requirements)
[![License: LGPL-3](https://img.shields.io/badge/License-LGPL--3-0E8C8A)](LICENSE)
[![LLM](https://img.shields.io/badge/AI-OpenAI%20·%20Claude%20·%20Ollama%20·%20Bedrock-A34E78)](#configure)

<img src="docs/hero.png" alt="Asking the assistant for recent sales orders" width="820"/>

</div>

An agentic assistant docked in the Odoo backend. It answers questions from your live database in
plain language — and with your confirmation it creates records, edits them, and runs workflow
actions. Always as the logged-in user, always within Odoo's access rights. This branch targets
Odoo 20 Community and includes a German interface.

[Changelog](CHANGELOG.md)

## Highlights

- **Answers from your data** — "How many contacts do we have?", "Show the 5 most recent sale orders."
- **Knows what's on your screen** — turn on **Share screen context** to share the page title and a
  recognised record reference. Specify list filters in your request. Screen sharing is off by default.
- **Exports on request** — "give me these as CSV" produces a downloadable file, respecting your
  access rights.
- **Schedules follow-ups** — "remind me to call them Friday" proposes an Odoo activity on the
  record, assigned to you.
- **Finds what you mean** — partial or misspelled names resolve to the right record instead of a
  false "not found".
- **Hands you documents** — "PDF of this invoice" returns the real document as a download.
- **Reads your uploads** — attach a document with the paperclip and ask questions, compare figures,
  or prepare an Odoo draft. Local OCR reads scanned PDFs and JPG, JPEG or PNG document photos.
  [Supported formats and OCR setup](#document-uploads)
- **Knows a record's story** — "what happened on this order?" reads the chatter: notes, who changed
  what, and open activities.
- **Totals & reporting** — sums, averages and counts computed in the database with one query
  (revenue, COGS, margins — grouped by account, month, anything), never by paging thousands of rows.
- **Creates & edits** — draft a sales order, update a field, translate a record.
- **Runs workflow actions** — confirm an order, post an invoice, validate a delivery, cancel, reset
  to draft. Only a curated set of safe buttons (see [Security](#security)).
- **Asks before acting** — review the proposed values, record IDs and a sample of current values
  where available. Click **Execute** or **Decline** in the chat to decide.
- **Answers stock questions** — "can we ship 50 now?", "when does more arrive?" — on hand, reserved,
  free to ship, incoming receipts with dates.
- **Conversation history** — every chat is kept: search, switch, rename and delete past
  conversations, with titles taken from your first question.
- **Reads beautifully** — Markdown tables and code blocks with one-click copy, sanitised HTML.
- **Feels native** — five themes (Classic, Ocean, Sunset, Studio, and a mono Terminal), per-window
  light/dark, three text sizes, resizable panel. Preferences persist per browser.

<div align="center">

| Database totals in one query | Quick settings | Dark mode |
|:---:|:---:|:---:|
| <img src="docs/card_totals.png" width="250"/> | <img src="docs/card_settings.png" width="250"/> | <img src="docs/card_dark.png" width="250"/> |

</div>

## The tools it uses

| Tool | Purpose |
|---|---|
| `get_model_schema` | Inspect a model's fields |
| `read_odoo_records` | Search & read (paged) |
| `count_odoo_records` | Exact counts |
| `aggregate_odoo_records` | SUM / AVG / MIN / MAX / COUNT, with group-by |
| `resolve_record` | Find records from partial or misspelled names |
| `read_chatter` | A record's history: notes, field changes, activities |
| `render_report` | The record's standard PDF (invoice, quote…) as a download |
| `check_stock` | Availability: on hand, free to ship, incoming with dates |
| `my_activities` | Your open and overdue to-dos |
| `list_attachments` | Files on a record, with download links |
| `export_odoo_records` | CSV export with a download link |
| `schedule_activity` | Follow-up reminder (activity) on a record *(confirmation required)* |
| `create_odoo_record` | Create a record *(confirmation required)* |
| `update_odoo_records` | Update *(confirmation required)* |
| `update_odoo_record_translations` | Field translations *(confirmation required)* |
| `delete_odoo_records` | Delete *(confirmation required)* |
| `run_odoo_action` | Workflow buttons: confirm / post / validate / cancel *(confirmation required)* |

## Security

- The assistant reads and changes business records **as the logged-in user**, subject to Odoo's
  access rights and record rules. Internal users can access their own conversations.
- **Read-only by default** for business records. Administrators can enable **Allow changes after
  confirmation** in Settings. Chat history and exports still work in read-only mode.
- **Code-enforced confirmation** — proposals are tied to the user, company and conversation, and
  expire after ten minutes. The chat's **Execute** button is required to run an action.
- **`run_odoo_action` uses an allowlist** of no-argument workflow buttons (`action_confirm`,
  `action_post`, `action_cancel`, `action_draft`, `button_validate`, …). The list lives in
  `METHODS` in [ai_pending_actions.py](odoo_ai_chatbot/models/ai_pending_actions.py).
- A **model blocklist** protects sensitive models such as users, payment tokens and system
  parameters.

> Workflows that need additional input in an Odoo wizard are completed in the original Odoo form.

## Requirements

- Odoo 20 Community · Python 3.12+ · Odoo modules `base` and `web`
- Features for chatter, inventory and sales use the relevant apps when installed.
- An AI backend: an OpenAI or Anthropic API key, a local Ollama server, Amazon Bedrock, or any
  OpenAI-compatible endpoint
- Python packages from [`odoo_ai_chatbot/requirements.txt`](odoo_ai_chatbot/requirements.txt).
  Amazon Bedrock additionally needs `boto3` with Converse support.

## Install

```bash
# 1. Clone into your Odoo addons directory
cd /path/to/your/addons
git clone --branch 20.0 https://github.com/DenisHoppe/odoo-ai-assistant.git

# 2. Install the Python dependencies (same environment Odoo runs in)
pip install -r odoo-ai-assistant/odoo_ai_chatbot/requirements.txt

# 3. Add the folder to your addons path (odoo.conf):
#    addons_path = ...,/path/to/your/addons/odoo-ai-assistant
```

In Odoo, use **Apps → Update Apps List**, then search for **AI Assistant** and install it.

> The module's technical name is `odoo_ai_chatbot` — keep that folder name inside the repo.

## Configure

Open **Settings → AI Assistant**, choose a provider and enter a model that supports tool calls.

| Provider | API Key | Model | Base URL |
|---|---|---|---|
| **OpenAI** | your key | `gpt-4o-mini` | — |
| **Anthropic (Claude)** | your key | `claude-3-5-sonnet-latest` | — |
| **Ollama** (local, private) | *(optional)* | `qwen3:latest` | `http://localhost:11434` |
| **OpenAI-compatible** (Groq, OpenRouter, vLLM, LM Studio…) | if required | provider's model id | API base URL, typically ending in `/v1` |
| **Amazon Bedrock** | AWS keys | model id | — |

Open the assistant from the **wand icon** in the systray. Administrators can also open the
**AI Chatbot** app tile to see the sessions available to them.

Set **Header icon color** in **Settings → AI Assistant → Appearance** to use the theme color,
white or dark. Save and reload Odoo to apply the database-wide setting.

> The OpenAI-compatible provider appends `/chat/completions` to the base URL. For Ollama, enter the
> server URL and make sure it is reachable from Odoo. In Docker, `localhost` refers to the Odoo container.

## Document uploads

Use the **paperclip** in the chat to attach up to three files. Supported formats are PDF, DOCX,
XLSX, CSV, UTF-8 text, Markdown, JPG, JPEG and PNG. The limit is 8 MB per file and 12 MB per
message.

Ask a question with the upload, for example “Compare the line items in these two files”. Sending
files without a question requests a summary. Recent uploads remain available for follow-up
questions in the same conversation.

The Odoo server extracts the text and passes it to the configured AI provider. The original files
and rendered images stay on the Odoo server during processing. The chat history stores the filenames
and extracted text, and deleting the conversation removes that stored content.

### Optional OCR setup

Install [the optional OCR packages](odoo_ai_chatbot/requirements-ocr.txt) for the Python version
and platform running Odoo. Download the German (`deu.traineddata`) and English (`eng.traineddata`)
models and set `TESSDATA_PREFIX` to their directory. [Tesseract language data](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0)

For Docker deployments with a persistent read-only add-ons mount, place the optional packages in
`.odoo_ai_chatbot_ocr/python` and the language models in `.odoo_ai_chatbot_ocr/tessdata`. Put
`.odoo_ai_chatbot_ocr` alongside the `odoo_ai_chatbot` folder. This setup discovers the language
files automatically.

OCR reads scanned PDF pages and still images in German and English. Existing text layers are used
where readable. Still images are limited to 50 megapixels and photo orientation metadata is applied
when present. Split PDFs that require OCR on more than 20 pages into excerpts.

## Tests

Use a disposable Odoo 20 Community database with this repository on the Odoo add-ons path.

```sh
odoo -d assistant_test -i odoo_ai_chatbot --test-tags /odoo_ai_chatbot --stop-after-init
```

## Credits

Based on the original **AI Chatbot** by Tarang Kushwaha. NullNaveen added aggregation, workflow
actions, multi-provider support, a code-enforced confirmation gate, security hardening, Markdown
rendering, and a themed, resizable UI. [Original add-on](https://github.com/tarang7651/odoo_ai_chatbot) · [Upstream AI Assistant](https://github.com/NullNaveen/odoo-ai-assistant)

## License

[LGPL-3](LICENSE)
