# Running the listener on a free Google Cloud machine

The listener needs to stay connected to the AIS feeds around the clock. GitHub
Actions is meant for building and publishing software, not for always-on jobs, so
the listener runs on one small free machine instead. GitHub still runs the weekly
checks, the daily health check, and hosts the site.

Google Cloud's free tier includes one e2-micro machine with a 30 GB standard disk
in Oregon (us-west1), Iowa (us-central1) or South Carolina (us-east1), and 1 GB of
outbound data a month. The listener uses a small fraction of that. Free-tier terms
can change, so check the [free tier page](https://cloud.google.com/free/docs/free-cloud-features#compute)
once a year.

## 1. Create the account (about 10 minutes)

1. Sign up at [cloud.google.com/free](https://cloud.google.com/free). It asks for a card
   to verify identity; the free tier itself is not charged.
2. In **Billing > Budgets & alerts**, create a budget of **$1** with email alerts, so you
   hear about any charge at once.

## 2. Create the machine

**Compute Engine > VM instances > Create instance**, then set exactly:

| Setting | Value |
| --- | --- |
| Name | `shadow-fleet-listener` |
| Region | `us-east1` (South Carolina), `us-central1` or `us-west1` only |
| Machine type | **e2-micro** (General purpose, E2) |
| Boot disk | Debian 12, disk type **Standard persistent disk**, 30 GB |
| Firewall | leave both HTTP and HTTPS unticked (nothing connects in) |

The boot disk type matters: the default "Balanced" disk is **not** free.

## 3. Install the listener

Click **SSH** next to the machine (it opens a terminal in your browser) and paste:

```
curl -fsSL https://raw.githubusercontent.com/xavierndavis-creator/shadow-fleet-tracker/main/deploy/setup.sh | sudo bash
```

The first run prints a deploy key (a line starting `ssh-ed25519`). Then:

1. In GitHub: **repository > Settings > Deploy keys > Add deploy key**, paste the line,
   tick **Allow write access**, save. The key works only for this repository.
2. Save your aisstream key on the machine (it never appears in logs or in git):
   `sudo nano /etc/shadow-fleet/listener.env`, put the key after `AISSTREAM_API_KEY=`,
   then Ctrl+O, Enter, Ctrl+X.
3. Paste the same `curl ... | sudo bash` command again. It starts the listener.

## Day to day

- Logs: `sudo journalctl -u shadow-fleet-listener -f`
- Restart after changing the key: `sudo systemctl restart shadow-fleet-listener`
- Stop: `sudo systemctl stop shadow-fleet-listener`

The listener publishes positions every 3 hours (`LISTEN_SECONDS` in the env file).
It pulls code changes from GitHub before each pass, so updates to the repository
reach it automatically. If it stops publishing, the daily health check on GitHub
opens an issue within a day.
