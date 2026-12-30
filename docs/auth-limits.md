# Authentication rate limits

Revision 0014 adds a shared counter table for PostgreSQL and SQLite. Run the
[database upgrade](schema.md) before switching traffic to the new release.
Keep the same signing secret, clock and limit settings across workers.

Each route counts validated requests, including successful ones. Each IP and
normalized email has a separate window starting with its first request.
Already verified accounts skip resend delivery. A blocked request receives
HTTP 429 and a Retry-After header in seconds. Retrying does not extend the
window. An email refusal still uses one IP attempt.

| Route | IP attempts | Email attempts | Variable prefix |
| --- | ---: | ---: | --- |
| /auth/register | 30 | 5 | AUTH_REGISTER |
| /auth/login | 60 | 10 | AUTH_LOGIN |
| /auth/forgot-password | 20 | 3 | AUTH_FORGOT |
| /auth/resend-verification | 20 | 3 | AUTH_RESEND |

Set AUTH_WINDOW_SECONDS to change the default five minutes. Append
_IP_LIMIT or _EMAIL_LIMIT to each prefix to adjust that counter. All values
must be positive integers. Existing windows retain their original expiration.
The maintenance loop removes expired counters. Identifiers are keyed hashes
of the route, identifier type and value. Rotating the signing secret resets
the effective counters.

Configure Uvicorn to accept forwarded client addresses only from trusted
proxies. Verify client addresses at deployment. A shared proxy or office
network may otherwise exhaust one IP limit. Repeated requests for one email
can temporarily delay legitimate sign-ins. Monitor 429 rates and tune the
limits for your traffic. Use upstream controls for malformed requests and
traffic spikes before they reach the application.
