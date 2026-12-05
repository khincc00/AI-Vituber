# Khin — AI VTuber (TikTok Live)

- `Open-LLM-VTuber/` — server desktop (fork Open-LLM-VTuber) + Khin Studio (`/studio`), mode Trendi, Gemini search grounding, Fish TTS.
- `KhinApp-v2/` — aplikasi Android (Kotlin Compose), 2 karakter, panel API terpisah.
- `tools/trends.py` — pengumpul trend harian (stdlib saja).

## API key
Tidak ada API key di repo ini. Desktop membaca dari environment variable:
`GEMINI_API_KEY`, `GROQ_API_KEY`, `XAI_API_KEY`, `FISH_API_KEY`, `ELEVENLABS_API_KEY`.
Android: isi lewat panel **API Keys** di aplikasi (disimpan terenkripsi di HP).

## Model karakter
File model Live2D (BatGirl) dan Ababa 2D tidak ikut di-commit karena lisensi aset.
Salin ke `Open-LLM-VTuber/live2d-models/` dan `KhinApp-v2/app/src/main/assets/avatar/`.

## Jalankan
Desktop: `cd Open-LLM-VTuber && uv sync && uv run run_server.py` lalu buka http://localhost:12393/studio
Android: `cd KhinApp-v2 && ./gradlew assembleRelease`
