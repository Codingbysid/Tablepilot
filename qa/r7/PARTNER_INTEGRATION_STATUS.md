# Partner integration status

Screenshot 30 and the health API:

| Partner | State | Mode |
| --- | --- | --- |
| WhatsApp | SIMULATED | fake |
| Gemini | DEGRADED | configured-unverified |
| Swiggy Dineout | SIMULATED | fake |
| Zomato | SIMULATED | fake |
| District | SIMULATED | fake |

Simulated integrations are not shown as connected. A configured Gemini key is not treated as a live verified connection.

Existing fake-provider tests for WhatsApp and aggregators remain the local verification path. No live partner writes or customer messages were sent.

Status: verified using simulated external dependencies. Live sandboxes BLOCKED.
