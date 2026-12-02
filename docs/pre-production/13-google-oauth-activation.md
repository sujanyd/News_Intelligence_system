# 13 — Post-Deployment Google OAuth Activation Guide

Google Sign-In is **securely disabled by default** until you deploy to your production domain and configure a real Google OAuth 2.0 Web Client ID. All simulated/mock account pickers have been removed.

## 1. Prerequisites
- Parallax deployed on a live HTTPS domain (e.g. `https://parallax.yourdomain.com`).

## 2. Google Cloud Console Setup
1. Open [Google Cloud Console → APIs & Services → Credentials](https://console.cloud.google.com/apis/credentials).
2. Configure the **OAuth consent screen** (External, add app name "Parallax", support email, Privacy Policy URL, and Terms of Service URL).
3. Click **Create Credentials → OAuth client ID → Web application**.
4. Under **Authorized JavaScript origins**, add:
   - `https://parallax.yourdomain.com`
   - *(Optional for local staging only)* `http://localhost:5173`
5. Copy the generated **Client ID** (`*.apps.googleusercontent.com`). *(No Client Secret is needed for Google Identity Services ID-token verification.)*

## 3. Activate in Parallax
1. Set the backend environment variable:
   ```bash
   GOOGLE_CLIENT_ID="1234567890-abcdef.apps.googleusercontent.com"
   ```
2. Set the frontend build-time variable and rebuild the frontend bundle:
   ```bash
   VITE_GOOGLE_CLIENT_ID="1234567890-abcdef.apps.googleusercontent.com"
   ```
3. Restart backend & redeploy frontend.

## 4. Security Guarantees Automatically Enforced Once Activated
- Backend verifies Google RS256 ID token signatures against `https://www.googleapis.com/oauth2/v3/certs`, validating `aud == GOOGLE_CLIENT_ID`, `iss`, `exp`, and `email_verified == true`.
- Arbitrary unverified profile payloads are rejected (`422`).
- New Google users always receive `USER` role (never `ADMIN`).
- Duplicate Google accounts are prevented via immutable `provider_user_id` (`sub`).
- Existing local password accounts are **never** automatically taken over by email match (`409 Conflict` — users must sign in with password and explicitly link via `POST /api/v1/auth/google/link`).
- If MFA is enabled on an account (especially an Admin account), Google sign-in **cannot bypass TOTP MFA** (`403 mfa_required` challenge is still enforced).
