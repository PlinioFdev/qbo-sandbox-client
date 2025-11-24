# QuickBooks Online Sandbox Client (Python)

This is a small **QuickBooks Online (QBO) sandbox client** written in Python.  
It handles **OAuth 2.0 authentication**, token refresh, calls to QBO endpoints and basic parsing of accounting reports into **pandas DataFrames**.

The goal of this project is to provide a clean, script-style client to explore the QBO API in the sandbox environment and to serve as a learning playground for API integrations, OAuth and data handling.

---

## ✨ Features

- OAuth 2.0 (Authorization Code flow) for QBO sandbox
- Automatic token refresh using the refresh token
- Environment-based configuration using `.env` and `python-dotenv`
- Helper functions to call QBO endpoints and return raw JSON
- Basic parsing of `/reports` responses into monthly tables with **pandas**
- Simple logging for debugging and visibility

---

## 🧱 Tech stack

- Python 3  
- `requests` / `requests-oauthlib`  
- `pandas`  
- `python-dotenv`  
- QuickBooks Online (sandbox API)

---

## ⚙️ Environment variables

All sensitive values are read from the environment.  
Use the provided `.env.example` as a template:

```env
QBO_CLIENT_ID=your_client_id
QBO_CLIENT_SECRET=your_client_secret
QBO_REDIRECT_URI=http://localhost:8080/callback
QBO_ENV=sandbox
QBO_REALM_ID=1234567890
