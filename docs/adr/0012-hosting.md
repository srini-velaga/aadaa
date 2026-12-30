# 0012 · Hosting for the demo and later the public app

Accepted for [RKI-57](https://linear.app/rkive15/issue/RKI-57). The steps are in
the [deployment guide](../deployment.md).

## Decision

Run the web app on Vercel Hobby, the API container on Cloud Run and PostgreSQL on
Supabase Free. Only the recruiter demo is set up now, at no expected cost.

The demo and any later environment with real users are separate: each has its own
Google Cloud, Supabase and Vercel project, passwords and service account. The same
code, image and steps serve both. So the demo has no route to real data, and adding
the public environment needs new projects but no rebuild.

- The demo API receives only the `finance_demo_reader` login, which can read and not
  write. The web app receives only the API's address.
- A database that is not local is refused unless `PGSSLMODE=verify-full`, so a
  missing setting stops the app and never weakens the connection.
- Supabase's own API roles lose access to our tables, and its Data API stays off.
  Only our API reads the database.
- The API runs at most one instance with 10 requests at a time, which bounds the bill.
  Opening a connection takes about half a second, so an instance keeps up to five and
  reuses them ([RKI-63](https://linear.app/rkive15/issue/RKI-63)). Two instances can
  overlap during a deployment, which stays under the 15 connections that Supabase Free
  allows its pooler. The owner is set for one transaction only, so a reused connection
  carries none over.

## Alternatives and consequences

Neon wakes itself after a quiet period, while a Supabase Free project can pause and
stay down until someone resumes it. Supabase was chosen because the public version
needs it for sign-in ([0004](0004-verified-sessions.md)). Supabase Pro never pauses
and costs from USD 25 a month.

Running the API on Vercel as well would remove one account, but the API already
builds as a container that any host can run.

Automated deployment came with [0054](0054-publishing-the-demo.md), for the demo only. It also
says why there is no OpenTofu and no permanent staging copy.
