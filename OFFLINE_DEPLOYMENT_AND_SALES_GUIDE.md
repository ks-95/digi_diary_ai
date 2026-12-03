# Complete Offline Police Station Deployment, Security & Commercial Sales Guide

## 1. Why Offline-First Sells to Police Stations
Police case diaries, FIRs, Sec. 180 BNSS witness statements, CDR/IPDR records, and bank KYC details are **legally confidential**. Cloud AI SaaS (sending raw FIRs/CDRs to external APIs) often fails Police IT / Cyber Cell security clearance.

This upgraded `cyber_bro_v1.0` repository separates **two deployment modes** with one codebase:
- **`DEPLOYMENT_MODE=DEMO_CLOUD`** (used in `render.yaml` on Render + Supabase): Uses Gemini/OpenAI + Supabase Postgres so you can demonstrate the Web UI and Flutter mobile app live to Police officers or buyers from any browser/phone using **synthetic demo cases only**.
- **`DEPLOYMENT_MODE=STATION_OFFLINE`** (used in `compose.offline.yaml` and `start_offline.ps1`): **Hard-blocks Gemini and OpenAI in code** (`services/ai_provider.py` and `services/agent_engine.py`). All FIRs, CDs, Seizure Lists, Statements, Chargesheets, Officer Training samples, and Local Ollama inference stay **100% inside the Police Station LAN**.

---

## 2. How to Package & Deliver Completely Offline (Air-Gapped)
1. **Docker Image + Ollama Model Bundle (Zero Internet at Station)**:
   - On your build machine (with internet), build the app image and pull Ollama models:
     ```bash
     docker compose -f compose.offline.yaml build
     docker save -o digital-diary-offline.tar cyber_bro_v10-api postgres:16-alpine ollama/ollama:latest
     ```
   - Pull your chosen Ollama models (`llama3.1:8b` and optionally `minicpm-v:latest` for scanned FIR OCR) into the `station_ollama_models` volume and archive it, OR copy `%USERPROFILE%\.ollama\models` onto an encrypted USB drive.
2. **At the Police Station (No Internet Needed)**:
   - Load the Docker images (`docker load -i digital-diary-offline.tar`), copy the Ollama models directory, set a unique random `JWT_SECRET_KEY` and `LICENSE_SIGNING_SECRET` in `.env.offline`, and start:
     ```bash
     docker compose -f compose.offline.yaml --env-file .env.offline up -d
     ```
   - Every station PC/laptop on the LAN and the Flutter mobile app on station Wi-Fi connects to `http://<station-server-ip>:8000`.
3. **Recommended Station Hardware**:
   - **Minimum (CPU / Rule-Engine + small 3B LLM)**: 16 GB RAM, 256 GB SSD.
   - **Recommended (Fast 8B LLM + Vision OCR)**: Desktop/Workstation with **NVIDIA RTX 3060 12GB / RTX 4060 Ti 16GB**, 32 GB RAM, 512 GB NVMe SSD + UPS + automated encrypted daily Postgres backup.

---

## 3. Subscription & Signed Offline License Keys
Even without internet at the Police Station, you keep full licensing control:
- Set `BILLING_ENFORCED=true` and `LICENSE_SIGNING_SECRET=<your-private-secret>` in the station's `.env.offline` (or compile/embed your verification secret).
- Issue signed offline license keys from your office using:
  ```bash
  python scripts/generate_station_license.py --station "Cyber Crime PS Jhargram" --district "JHARGRAM P D" --plan "STATION_OFFLINE_PRO" --max-officers 25 --expires "2027-12-31T23:59:59+00:00"
  ```
- Send the `DD-LIC-...` key to the station (WhatsApp/email/printout). The O.C. pastes it into **Ollama, License & Stats → Activate Offline License**, unlocking all 25 officer seats until the expiry date.

---

## 4. Zero-PII Performance Monitoring (Data Engineering)
- Every time the 7-stage agent runs or an officer approves a draft into Training Studio, `services/telemetry_service.py` records **only operational metadata**:
  - `station_hash` (16-char SHA-256 hash — no raw station/officer PII)
  - `skill_key` (`fir_analysis`, `first_cd`, `subsequent_cd`, `seizure_and_cd`, `statement_and_cd`, `nil_progress_cd`, `chargesheet`)
  - `ai_provider` / `model_used` / `latency_ms` / `rules_applied` / `officer_approved_for_training` / `rule_pack_version`
- **Zero case facts, complainant names, accused names, phone numbers, or bank accounts** are ever stored in `agent_telemetry_events`.
- Stations can export `zero_pii_agent_telemetry.csv` (`/api/admin/telemetry/export-csv`) for monthly performance review, or sync telemetry when connected.

---

## 5. Security Checklist Before Selling to Police / GeM
1. **LAN HTTPS**: Use `Caddyfile` with a local internal CA / self-signed TLS cert on the station LAN so Flutter & browsers connect over HTTPS.
2. **Disk Encryption**: Enable BitLocker (Windows) or LUKS (Linux) on the station server hosting Postgres & `storage/evidence/`.
3. **Database Backups**: Schedule daily `pg_dump` backups to a locked station external drive.
4. **Pricing Tiers to Pitch**:
   - **Single Police Station / Cyber Cell License**: Annual station license (up to 25 officers) + onboarding/training on station templates.
   - **District Police / Commissionerate License**: Central District GPU server serving all PSs over Police Intranet (CCTNS/SWAN) + custom state PRB form pack updates.
