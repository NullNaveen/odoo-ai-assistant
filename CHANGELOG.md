# Changelog

## 20.0.1.4.0 — 2026-12-19

- Add a database-wide header icon color setting under **Settings → AI Assistant → Appearance**.
  The icon follows the theme by default. Administrators can choose white or dark.
- Keep the wand animation and respect the browser's reduced-motion preference.

## 20.0.1.3.2 — 2026-12-18

- Restore the wand's original size, transparent background and hover animation. Use a white
  icon on dark headers.

## 20.0.1.3.1 — 2026-12-18

- Improve the contrast of the chat button in the header.

## 20.0.1.3.0 — 2026-12-18

- Accept JPG, JPEG and PNG document photos for local OCR. Apply orientation metadata when
  present.

## 20.0.1.2.0 — 2026-12-18

- Add optional local OCR for scanned PDF pages in German and English. PDFs can mix scanned
  pages and existing text layers.

## 20.0.1.1.0 — 2026-12-18

- Attach PDF, DOCX, XLSX, CSV, UTF-8 text and Markdown files to chat messages. The assistant
  can use the extracted text for follow-up questions.
- Process files on the Odoo server. The configured AI provider receives the extracted text.
  The chat history stores the filenames and text.

## 20.0.1.0.1 — 2026-12-18

- Send only supported assistant message fields in Chat Completions follow-up requests so
  OpenAI-compatible routers can process tool results.

## 20.0.1.0.0 — 2026-12-17

- Port the `odoo_ai_chatbot` add-on to Odoo 20 Community with `base` and `web` dependencies.
  Update the Owl 3 chat panel, settings APIs and access rules.
- Add a German interface and use the providers' APIs directly. Bedrock uses the optional
  `boto3` dependency.
- Default to read-only access for business records. When changes are enabled, require explicit
  approval in the chat to create, update or delete records, schedule activities, update
  translations or run workflow buttons.
- Keep screen context sharing off by default. Session and message access is scoped to the owner.

## Deployment

Use the Odoo 20 branch with an Odoo 20 Community installation. Existing Odoo 19 databases
require an Odoo database upgrade before installing this version. When updating this add-on
within Odoo 20, update the module and restart Odoo workers so the Python field definitions
and database views are loaded together. See the [installation and OCR instructions](README.md).
