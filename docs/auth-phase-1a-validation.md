# Phase 1A Auth Manual Validation

Run the stack and migrations:

```bash
cp .env.example .env
make up
make db-upgrade
```

To run the endpoint integration tests, provide a dedicated Postgres database URL:

```bash
TEST_DATABASE_URL=postgresql+asyncpg://dasman:dasman@localhost:5432/dasman_diabetes_test pytest backend/tests
```

The integration tests intentionally skip unless `TEST_DATABASE_URL` is set so they do not mutate the development database.

Register the first user. The first user becomes `Admin` and creates the first organization.

```bash
curl -s http://localhost:8000/api/auth/register \
  -H "content-type: application/json" \
  -d '{
    "email": "admin@example.com",
    "password": "very-strong-password",
    "display_name": "Admin User",
    "organization_name": "Dasman Diabetes Institute"
  }'
```

Login:

```bash
curl -s http://localhost:8000/api/auth/login \
  -H "content-type: application/json" \
  -d '{"email": "admin@example.com", "password": "very-strong-password"}'
```

Call `me` with the returned access token:

```bash
curl -s http://localhost:8000/api/auth/me \
  -H "authorization: Bearer ACCESS_TOKEN_HERE"
```

Refresh with the returned refresh token:

```bash
curl -s http://localhost:8000/api/auth/refresh \
  -H "content-type: application/json" \
  -d '{"refresh_token": "REFRESH_TOKEN_HERE"}'
```

Logout with the access token and latest refresh token:

```bash
curl -s http://localhost:8000/api/auth/logout \
  -H "authorization: Bearer ACCESS_TOKEN_HERE" \
  -H "content-type: application/json" \
  -d '{"refresh_token": "REFRESH_TOKEN_HERE"}'
```
