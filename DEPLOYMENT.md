# Deployment Guide

## Local Deployment

Follow the Quick Start in README.md.

## Streamlit Cloud Deployment

1. Push code to GitHub:
```bash
git init
git add .
git commit -m "SHA Claim Guard v1.0"
git remote add origin https://github.com/YOUR_USERNAME/sha-claim-guard.git
git push -u origin main
```

2. Create `packages.txt` for Linux dependencies:
```
tesseract-ocr
libtesseract-dev
libgl1
poppler-utils
```

3. Go to [share.streamlit.io](https://share.streamlit.io) and deploy.

4. Set main file path to `sha_claim_guard.py`.

## Database on Cloud

Streamlit Cloud has ephemeral storage. For production:
- Use the startup script approach
- Or connect to a persistent database (PostgreSQL, etc.)

## Security Notes

- Change default admin password immediately after first login
- Use strong passwords for hospital accounts
- The `uploads/` folder stores claim documents locally
