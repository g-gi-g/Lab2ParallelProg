## Telegram PDF Summarizer (Document AI + Gemini)

Бот приймає **PDF** у Telegram, робить **OCR через Google Cloud Document AI**, потім генерує **коротку витяжку через Vertex AI (Gemini)** і відправляє її назад у чат.

### 1) Підготовка в Google Cloud

- **Увімкни API** в своєму проєкті GCP:
  - Document AI API
  - Vertex AI API

- **Створи OCR processor**:
  - Google Cloud Console → Document AI → Processors → Create processor
  - Обери звичайний OCR (Document OCR)
  - Скопіюй `PROCESSOR_ID`
  - Запам’ятай `LOCATION` (наприклад, `eu` або `us`)

- **Сервісний акаунт**:
  - створи Service Account
  - створи JSON key (для локального запуску)
  - надай ролі (мінімально, для MVP):
    - Document AI API User (або еквівалентні дозволи на виклик processor)
    - Vertex AI User

### 2) Налаштування локально (Windows)

В корені проєкту створи `.env` на основі `.env.example` і заповни:

- `TELEGRAM_TOKEN`
- `GCP_PROJECT`
- `GOOGLE_APPLICATION_CREDENTIALS` (шлях до JSON ключа)
- `DOCAI_LOCATION`, `DOCAI_PROCESSOR_ID`
- `VERTEX_LOCATION` (зазвичай той самий регіон, що і `DOCAI_LOCATION`)
- `GEMINI_MODEL` (за замовчуванням `gemini-1.5-pro`)

### 3) Встановлення залежностей

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 4) Запуск

```bash
python bot.py
```

В Telegram відкрий бота, напиши `/start`, потім надішли PDF.

### 5) Якщо щось не працює (найчастіше)

- **403 / permission denied**: не вистачає ролей сервісному акаунту або не той проєкт/регіон.
- **404 processor not found**: неправильні `DOCAI_LOCATION` або `DOCAI_PROCESSOR_ID`.
- **Gemini помилка/модель недоступна**: зміни `GEMINI_MODEL` або `VERTEX_LOCATION` на регіон, де модель доступна.
- **Довгі документи**: бот робить chunking і “summary of summaries”, але дуже великі PDF можуть бути дорогими по токенах.

