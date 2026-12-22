# Hosting & Google AdSense Launch Checklist

## 1. Buy a Domain & Point DNS
- Buy a `.in` (Porkbun ~$7.83/yr or BigRock) or `.com` (Cloudflare Registrar ~$11.17/yr).
- Rent **1 Ubuntu 24.04 VPS** (1–2 GB RAM): DigitalOcean ($4–$6/mo) or Hetzner (~€6/mo).
- In your DNS dashboard, add two **A records** pointing to your VPS IP:
  - `@` → `<YOUR_VPS_IP>`
  - `www` → `<YOUR_VPS_IP>`
  *(If using Cloudflare DNS, start with proxy OFF / grey cloud until Caddy issues HTTPS, then switch to orange cloud with SSL mode = **Full (strict)**.)*

## 2. Prepare Your AdSense Files BEFORE Uploading
1. **`frontend/ads.txt`** — replace the comment line with the exact line AdSense gives you:
   ```text
   google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0
   ```
2. **`frontend/index.html`** — uncomment the `<script async src="https://pagead2.googlesyndication.com/...">` tag and replace `ca-pub-XXXXXXXXXXXXXXXX` with your real publisher ID.
3. Replace the two `.ad-slot` placeholders (`result-top` and `result-bottom`) with your `<ins class="adsbygoogle">` ad unit snippets once AdSense approves your domain.

## 3. Deploy on the VPS (Docker — Recommended, 1 Command)
SSH into your VPS (`ssh root@<YOUR_VPS_IP>`):
```bash
# Install Docker
curl -fsSL https://get.docker.com | sh

# Copy project folder to /opt/jntuh-portal (via scp/rsync/git), then:
cd /opt/jntuh-portal
cp backend/.env.prod.example backend/.env.prod
nano backend/.env.prod     # set a strong random ADMIN_KEY
nano Caddyfile             # replace yourdomain.in with your real domain

# Build & launch (automatic HTTPS + SQLite persistence + 60s link watcher)
docker compose up -d --build
```
Verify:
- `https://yourdomain.in` → loads your site over HTTPS
- `https://yourdomain.in/ads.txt` → returns your AdSense line (`200 OK`)
- `https://yourdomain.in/privacy.html` → loads your Privacy Policy
- `https://yourdomain.in/api/health` → returns `{"status":"ok",...}`

*(Note: Keep `--workers 1` while using SQLite + in-process `TTLCache`/`asyncio.Queue`. When traffic grows past ~20K+ students/day, move to PostgreSQL + Redis + RabbitMQ to run multiple workers.)*

## 4. Alternative: Bare Ubuntu (No Docker)
```bash
sudo apt update && sudo apt install -y python3-venv python3-pip caddy
cd /opt/jntuh-portal/backend
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
cp .env.prod.example .env.prod && nano .env.prod
sudo cp ../deploy/jntuh-portal.service /etc/systemd/system/
sudo systemctl enable --now jntuh-portal
sudo cp ../Caddyfile /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

## 5. Submit Site to Google AdSense
1. In **AdSense → Sites → Add site**, enter `yourdomain.in`.
2. Choose **AdSense code snippet** or **ads.txt** verification (both are already wired in!).
3. Click **Request review**.
4. **Important approval tip:** Google sometimes rejects single-input-box pages as *"low value content"*. If you get rejected, add a helpful static section or pages (e.g., **SGPA/CGPA formula guide, R18/R22/R25 grading table, FAQ, About, Contact email**) so reviewers see genuine original student content.

## 6. Backups
Your SQLite DB lives in the Docker volume `portal_data` (`/data/jntuh_portal.db`). Back it up weekly:
```bash
docker compose cp portal:/data/jntuh_portal.db ./backup-$(date +%F).db
```
