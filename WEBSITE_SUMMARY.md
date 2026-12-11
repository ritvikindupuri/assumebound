# AssumeBound website

The site in `website/` is a Next.js app for account signup, login, an AWS role, and API keys. It does not take payment.

## Pages

- `/` landing page
- `/signup` and `/login`
- `/dashboard` shows the external ID, a CloudFormation launch link, the role ARN field, and API keys
- `/demo` is a static before/after of a prompt-injection story

There is no password-reset page. `POST /api/auth/request-reset` and `POST /api/auth/reset-password` exist.

## API routes

| Route | Methods |
| --- | --- |
| `/api/auth/signup` | POST |
| `/api/auth/login` | POST |
| `/api/auth/logout` | POST |
| `/api/auth/me` | GET |
| `/api/auth/request-reset` | POST |
| `/api/auth/reset-password` | POST |
| `/api/dashboard/tenant` | GET, PUT |
| `/api/dashboard/api-keys` | GET, POST, DELETE |

Those handlers import `website/src/lib/*`. That directory is not in the git tree because the root `.gitignore` rule `lib/` matches `website/src/lib/`. `npm run build` cannot succeed from this tree until those modules are restored.

## Run locally

```bash
cd website
npm install
npm run dev
```

Deploy notes are in [DEPLOY.md](DEPLOY.md).
