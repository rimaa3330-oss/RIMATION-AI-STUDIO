# RIMATION AI STUDIO — Public Multi-User v1.0

## কী কাজ করে
- Email + password signup/login; user session cookie
- আলাদা user dashboard ও credit balance
- Bengali/English TTS via server-installed eSpeak NG (কোনো ElevenLabs/Cartesia API key নয়)
- Multi-character dialogue lines, পৃথক voice/language নির্বাচন, WAV merge
- Per-user generation history ও audio files
- Admin dashboard: user list, usage stats, credit adjustment
- Docker deployment ও persistent `/data` volume

## গুরুত্বপূর্ণ voice quality note
এই v1-এ eSpeak NG ব্যবহার করা হয়েছে কারণ এটি CPU server-এ self-host করা যায় এবং Bengali/English voice দেয়। এটি API-free এবং বাস্তবে WAV তৈরি করে, তবে কণ্ঠ robotic/কম natural হতে পারে। এটি Maya2 বা অন্য neural voice model নয়। Neural-quality voice-এর জন্য GPU server ও আলাদা model adapter/integration দরকার। Model license এবং Bengali sample quality যাচাই ছাড়া production-এ neural model চালু করো না।

## Local run (PC/Linux)
1. Docker install করো।
2. `.env.example` কপি করে `.env` বানাও; `ADMIN_EMAIL`-এ নিজের admin email বসাও।
3. `docker compose up --build -d`
4. Browser-এ `http://localhost:8000` খোলো।
5. `ADMIN_EMAIL`-এর সাথে মিলে এমন email দিয়ে প্রথম account create করলে সেটি admin হবে।
6. `/api/health` খুলে service status দেখো।

## Cloud deploy (Render)
1. এই project GitHub repository-তে upload করো।
2. Render-এ New → Blueprint দিয়ে repository connect করো।
3. `ADMIN_EMAIL` environment variable-এ admin email দাও।
4. Deploy করো। Persistent disk `/data` mount হওয়া নিশ্চিত করো।
5. প্রথমবার admin email দিয়ে signup করো; তারপর admin dashboard পাবে।
6. Render domain-এ HTTPS হলে `COOKIE_SECURE=true` রাখো।

## নিরাপত্তা / Production
- Public deploy করার আগে domain, HTTPS, backups, monitoring, abuse controls ও privacy policy যোগ করো।
- SQLite + single instance এই starter-এর জন্য; বড় traffic হলে PostgreSQL এবং object storage-এ migrate করতে হবে।
- Rate limits ও email verification এই release-এ নেই। Public launch-এর আগে এগুলো যোগ করা উচিত।
- Admin account-এর জন্য শক্তিশালী password ব্যবহার করো। ADMIN_EMAIL secret নয়, কিন্তু deployment env-এ রাখবে।
- `.env`, passwords, database file বা session tokens কখনো public GitHub-এ দেবে না।
- Voice cloning নেই; অন্যের কণ্ঠ অনুমতি ছাড়া নকল করার সুবিধা এই app-এ নেই।

## Credit rules
Generation cost = প্রতি ৩০০ character-এ ১ credit (minimum 1). Signup-এ `START_CREDITS` credits।
Admin dashboard থেকে +/-10 করে credits adjust করা যায়।

## API endpoints
- `POST /api/signup`, `POST /api/login`, `POST /api/logout`
- `GET /api/me`, `GET /api/history`
- `POST /api/generate`
- `GET /api/admin/summary`, `POST /api/admin/credits/{user_id}?amount=10`
- `GET /api/health`

## Limitations
This is a functional deployable v1 starter, not a fully audited enterprise SaaS. No payment gateway, no email OTP, no neural-quality TTS, no horizontal scaling. For many public users, move DB to PostgreSQL and audio to S3-compatible storage.
