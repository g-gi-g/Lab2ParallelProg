import os
from dataclasses import dataclass
from typing import Iterable, List

from dotenv import load_dotenv
from google.cloud import documentai
import vertexai
from vertexai.generative_models import GenerativeModel

from telegram import Update
from telegram.constants import MessageLimit
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters


load_dotenv()


@dataclass(frozen=True)
class Settings:
    telegram_token: str

    gcp_project: str
    docai_location: str
    docai_processor_id: str

    vertex_location: str
    gemini_model: str

    summary_language: str
    summary_max_chars: int


def load_settings() -> Settings:
    def req(name: str) -> str:
        v = os.environ.get(name, "").strip()
        if not v:
            raise RuntimeError(f"Missing required env var: {name}")
        return v

    return Settings(
        telegram_token=req("TELEGRAM_TOKEN"),
        gcp_project=req("GCP_PROJECT"),
        docai_location=os.environ.get("DOCAI_LOCATION", "eu").strip() or "eu",
        docai_processor_id=req("DOCAI_PROCESSOR_ID"),
        vertex_location=os.environ.get("VERTEX_LOCATION", os.environ.get("DOCAI_LOCATION", "eu")).strip() or "eu",
        gemini_model=os.environ.get("GEMINI_MODEL", "gemini-1.5-pro").strip() or "gemini-1.5-pro",
        summary_language=os.environ.get("SUMMARY_LANGUAGE", "uk").strip() or "uk",
        summary_max_chars=int(os.environ.get("SUMMARY_MAX_CHARS", "120000")),
    )


def _chunk_text(text: str, max_chars: int) -> List[str]:
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    chunks: List[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        window = text[start:end]

        # Prefer splitting on paragraph boundary near the end of the window.
        split_at = window.rfind("\n\n", max(0, len(window) - 2000))
        if split_at == -1:
            split_at = window.rfind("\n", max(0, len(window) - 2000))
        if split_at == -1:
            split_at = len(window)

        chunk = window[:split_at].strip()
        if chunk:
            chunks.append(chunk)

        start = start + max(1, split_at)

    return chunks


def _split_for_telegram(text: str, max_len: int) -> Iterable[str]:
    text = text or ""
    if len(text) <= max_len:
        yield text
        return

    start = 0
    while start < len(text):
        end = min(start + max_len, len(text))
        window = text[start:end]

        split_at = window.rfind("\n", max(0, len(window) - 500))
        if split_at == -1:
            split_at = window.rfind(" ", max(0, len(window) - 500))
        if split_at == -1:
            split_at = len(window)

        yield window[:split_at].rstrip()
        start = start + max(1, split_at)


def docai_ocr_pdf(*, settings: Settings, content: bytes) -> str:
    client = documentai.DocumentProcessorServiceClient()
    name = client.processor_path(settings.gcp_project, settings.docai_location, settings.docai_processor_id)

    req = documentai.ProcessRequest(
        name=name,
        raw_document=documentai.RawDocument(content=content, mime_type="application/pdf"),
    )
    result = client.process_document(request=req)
    return (result.document.text or "").strip()


def gemini_summarize(*, settings: Settings, text: str) -> str:
    vertexai.init(project=settings.gcp_project, location=settings.vertex_location)
    model = GenerativeModel(settings.gemini_model)

    prompt = f"""
Ти — асистент, який робить коротку витяжку документа.

Вимоги:
- Мова: українська.
- Якщо в документі мало змісту або це набір сканів/шуму — чесно скажи, що не вистачає читабельного тексту.
- Не вигадуй фактів, яких немає в тексті.

Формат відповіді:
1) Резюме (2–4 речення).
2) Ключові пункти (5–10 маркерів).
3) Важливі дані (дати/суми/імена/номери), якщо зустрічаються.

Текст документа:
{text}
""".strip()

    resp = model.generate_content(prompt)
    return (getattr(resp, "text", None) or "").strip()


def summarize_document_text(*, settings: Settings, text: str) -> str:
    chunks = _chunk_text(text, settings.summary_max_chars)
    if not chunks:
        return "Не знайшов читабельного тексту в документі (можливо, це скан низької якості або документ без текстового шару)."

    if len(chunks) == 1:
        return gemini_summarize(settings=settings, text=chunks[0])

    partials: List[str] = []
    for i, chunk in enumerate(chunks, start=1):
        partial = gemini_summarize(
            settings=settings,
            text=f"Частина {i}/{len(chunks)}:\n\n{chunk}",
        )
        partials.append(partial)

    joined = "\n\n---\n\n".join(partials)
    return gemini_summarize(
        settings=settings,
        text=f"Ось часткові витяжки по частинах документа. Зроби узагальнену фінальну витяжку без повторів:\n\n{joined}",
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("Надішли PDF — я витягну текст і зроблю коротку витяжку за змістом.")


async def on_pdf(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    msg = update.message
    doc = msg.document if msg else None
    if not doc:
        return

    if doc.mime_type != "application/pdf" and not (doc.file_name or "").lower().endswith(".pdf"):
        await msg.reply_text("Будь ласка, надішли саме PDF-файл.")
        return

    await msg.reply_text("Прийняв PDF. Розпізнаю текст…")
    tg_file = await doc.get_file()
    pdf_bytes = await tg_file.download_as_bytearray()

    try:
        text = docai_ocr_pdf(settings=settings, content=bytes(pdf_bytes))
    except Exception as e:
        await msg.reply_text(f"Помилка під час OCR (Document AI): {e}")
        return

    if not text.strip():
        await msg.reply_text("Не вдалося витягти текст (можливо, дуже погана якість скану).")
        return

    await msg.reply_text("Роблю витяжку…")
    try:
        summary = summarize_document_text(settings=settings, text=text)
    except Exception as e:
        await msg.reply_text(f"Помилка під час сумаризації (Gemini): {e}")
        return

    max_len = min(MessageLimit.MAX_TEXT_LENGTH, 4096)
    for part in _split_for_telegram(summary, max_len=max_len):
        if part.strip():
            await msg.reply_text(part)


def main() -> None:
    settings = load_settings()
    app = Application.builder().token(settings.telegram_token).build()
    app.bot_data["settings"] = settings

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(MessageHandler(filters.Document.PDF, on_pdf))

    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
