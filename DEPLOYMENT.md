# GATE Practice Platform - Deployment Guide

This guide describes how to deploy the platform to a production environment like Oracle Cloud Free Tier.

## 1. Production Architecture
The application runs on a Linux Virtual Machine using the following stack:
- **Nginx**: Reverse proxy to handle HTTPS, caching, and serving static files (assets, snapshots).
- **Gunicorn**: Production WSGI server running multiple workers.
- **Flask**: The application framework.
- **PostgreSQL**: Production-grade relational database for dynamic state (sessions, attempts, audits).

## 2. Server Preparation (Oracle Cloud)
1. Provision an **Always Free Compute Instance** (e.g., Ampere A1 Compute with Ubuntu 22.04).
2. Assign a public IP and configure the ingress rules to allow ports 80 (HTTP) and 443 (HTTPS).
3. SSH into the server and install prerequisites:
```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip nginx postgresql postgresql-contrib
```

## 3. Database Configuration (PostgreSQL)
1. Switch to the postgres user and launch `psql`:
```bash
sudo -u postgres psql
```
2. Create the database and user:
```sql
CREATE DATABASE gate_platform;
CREATE USER gate_user WITH ENCRYPTED PASSWORD 'secure_password';
GRANT ALL PRIVILEGES ON DATABASE gate_platform TO gate_user;
\q
```

## 4. Application Setup
1. Clone the repository into `/var/www/gate-platform`.
2. Create and activate a virtual environment:
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```
3. Create a `.env` file in the root directory:
```
FLASK_ENV=production
SECRET_KEY=generate_a_random_secure_string_here
DATABASE_URL=postgresql://gate_user:secure_password@localhost/gate_platform
```
*(Do not commit this `.env` file to Git)*

## 5. Gunicorn Configuration
Create a systemd service for Gunicorn: `/etc/systemd/system/gate_platform.service`
```ini
[Unit]
Description=Gunicorn instance to serve GATE platform
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=/var/www/gate-platform
Environment="PATH=/var/www/gate-platform/venv/bin"
ExecStart=/var/www/gate-platform/venv/bin/gunicorn --workers 4 --bind unix:gate_platform.sock -m 007 app:app

[Install]
WantedBy=multi-user.target
```
Enable and start it:
```bash
sudo systemctl start gate_platform
sudo systemctl enable gate_platform
```

## 6. Nginx Configuration
Create `/etc/nginx/sites-available/gate_platform`
```nginx
server {
    listen 80;
    server_name your_domain_or_ip;

    location / {
        include proxy_params;
        proxy_pass http://unix:/var/www/gate-platform/gate_platform.sock;
    }

    # Serve static questions assets and snapshots directly via Nginx
    location /questions/ {
        alias /var/www/gate-platform/questions/;
        expires 30d;
        add_header Cache-Control "public, no-transform";
    }
}
```
Enable it and restart Nginx:
```bash
sudo ln -s /etc/nginx/sites-available/gate_platform /etc/nginx/sites-enabled
sudo systemctl restart nginx
```

## 7. Verifying Deployment
Visit your IP/Domain. The application should load. 
Check `http://your_domain/health` to confirm database connectivity.
