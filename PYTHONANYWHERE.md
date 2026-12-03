# Deploying on PythonAnywhere

This app can run on PythonAnywhere's free web-app tier with SQLite. Keep the
database in your account's home directory, outside the application checkout,
so code updates do not overwrite it.

## Configure the account

1. Create a PythonAnywhere account and clone this repository into your home
   directory, for example `/home/<username>/iskcon-book-inventory`.
2. In a Bash console, create a virtual environment and install the requirements:

   ```bash
   cd ~/iskcon-book-inventory
   python3 -m venv ~/.virtualenvs/iskcon-book-inventory
   ~/.virtualenvs/iskcon-book-inventory/bin/pip install -r requirements.txt
   mkdir -p ~/iskcon-book-inventory-data
   ```

3. In the **Web** tab, create a **Manual configuration** web app using a Python
   version supported by the account. Set its virtualenv to
   `/home/<username>/.virtualenvs/iskcon-book-inventory`.
4. Edit the WSGI configuration file linked from the Web tab. Add the project
   directory to `sys.path`, configure the database and secret key, and import
   the lazy ASGI-to-WSGI adapter:

   ```python
   import os
   import sys

   project_dir = "/home/<username>/iskcon-book-inventory"
   if project_dir not in sys.path:
       sys.path.insert(0, project_dir)

   os.environ["DATABASE_PATH"] = (
       "/home/<username>/iskcon-book-inventory-data/inventory.db"
   )
   os.environ["SECRET_KEY"] = "<generate-a-long-random-secret>"
   os.environ["RAZORPAY_KEY_ID"] = "<Razorpay API key ID>"
   os.environ["RAZORPAY_KEY_SECRET"] = "<Razorpay API key secret>"
   os.environ["RAZORPAY_WEBHOOK_SECRET"] = "<Razorpay webhook secret>"

   from app.wsgi_adapter import application
   ```

   Replace `<username>` and set `SECRET_KEY` to a unique, randomly generated
   value. Keep all secrets in the WSGI file and do not commit them. The
   adapter starts its event-loop thread on the first request so it is created
   inside the uWSGI worker, not before the worker starts.
5. Set the Web tab's source code and working directory to
   `/home/<username>/iskcon-book-inventory`, then reload the web app.

## Updating a running deployment

After pulling new code into the checkout:

1. Run `git pull` in a Bash console inside the project directory.
2. Update dependencies in the virtual environment:

   ```bash
   ~/.virtualenvs/iskcon-book-inventory/bin/pip install -r requirements.txt
   ```

3. Click **Reload** on the **Web** tab. Python code changes are only picked up
   after a reload.
4. Hard-refresh the browser once (Ctrl+F5 / Cmd+Shift+R) so it drops any old
   HTML it cached before the update.

The app sends `Cache-Control: no-store` for HTML and `no-cache` for CSS/JS, and
the page references versioned asset URLs (`style.css?v=...`, `app.js?v=...`), so
later updates should appear without manual cache clearing. If a deployed page
still looks outdated, confirm the **Reload** step ran and check that no static
files mapping in the **Web** tab serves `index.html` directly, which would
bypass the app's cache headers.

Camera barcode scanning uses the mobile browser's camera and requires HTTPS
and camera permission. The scanner processes frames in the browser; camera
images are not uploaded to the app.

Bill area names are also resolved in the browser. The browser keeps the
coordinates it captured, asks OpenStreetMap (and a fallback geocoder if needed)
for the locality, and sends the label with the bill. This runs in the browser
because the free tier restricts outbound requests, which would leave the server
unable to reach the geocoder. If the device refuses location, the bill is still
saved, just without a bill area.

## Zone-specific UPI Direct QR codes

Super admins can edit a zone from **Locations** and upload a JPEG, PNG, or WebP
QR image (up to 5 MB). POS displays that zone's QR for UPI Direct payments,
including sales attributed to locations beneath the zone. If a zone has no
custom QR, POS uses `static/Temple.jpeg` for Temple Zone and
`static/TempleMataji.jpeg` for Temple Mataji Zone,
`static/Niradhar.jpeg` for Niradhar Ashram, `static/Gokulnagar.jpeg` for Gokul
Nagar, `static/PatelPark.jpeg` for Patel Park, and `static/Base.jpeg` for Base
Students. All other zones use the existing `static/upi-qr.jpeg` default. Use
**Remove custom override** in the zone editor to restore that zone's
supplied/default QR.

Uploaded images are stored in the `payment_qrs` directory beside
`DATABASE_PATH`, so they persist outside the checkout when the database is
configured outside the project. Include that directory in backups along with
the database.

## Razorpay UPI QR payments

Enable Razorpay's QR Codes feature for the account, then add the three
Razorpay environment variables shown in the WSGI example. The key ID and API
key secret are used only by the server to create one-time, fixed-amount UPI QR
codes. The webhook secret is configured separately in Razorpay when creating
the webhook; it is not the API key secret.

Create a webhook for the public HTTPS URL
`https://<your-domain>/api/razorpay/webhook` and subscribe to
`qr_code.credited` and `qr_code.closed`. Copy the webhook secret into
`RAZORPAY_WEBHOOK_SECRET`. The app verifies the signature against the exact
request body, settles an invoice only for a captured UPI payment of the
expected INR amount, and restores reserved stock when Razorpay closes an unpaid
QR. Do not test this flow with live credentials or real payments; use Razorpay's
test account and test keys for payment testing.

The webhook URL accepts POST only. Opening it in a browser sends GET and
answers with a small JSON report instead of a 404, for example
`{"ok": true, "method": "POST", "configured": true, ...}`. `configured: false`
means `RAZORPAY_WEBHOOK_SECRET` is missing from the WSGI file or the web app has
not been reloaded since it was added. A POST without a valid signature is
rejected with `400`, and a POST before the secret is configured returns `503`.

The app creates the schema and seeds demo data when it first starts. The seed
step only runs when there are no users. Change or remove the seeded demo
accounts immediately after first login. Never delete the separate data
directory when updating the checkout.

## Existing local database

If you need the inventory currently in `data/inventory.db`, copy that database
to `~/iskcon-book-inventory-data/inventory.db` before the first deployment.
Then ensure the WSGI `DATABASE_PATH` points to that copied file. Make a backup
before replacing it or importing further changes.

## Backing up the database

The repository includes `scripts/backup_database.py`. Run it from the project
checkout in a Bash console to create a timestamped, integrity-checked backup:

```bash
cd ~/iskcon-book-inventory
~/.virtualenvs/iskcon-book-inventory/bin/python scripts/backup_database.py \
  --database ~/iskcon-book-inventory-data/inventory.db \
  --backup-dir ~/inventory-backups
```

The script uses SQLite's online backup API, checks database integrity and
foreign-key consistency, and reports book, user, and stock counts. On
PythonAnywhere it restricts the backup directory and backup file permissions
to the account owner. Configure the **Tasks** tab to run this command daily if
scheduled tasks are available on your plan. Periodically download a backup to
another location and verify that it can be restored; backups on the same
account do not protect against loss of account access.

## Clearing inventory data while keeping users and locations

`reset_data.py` deletes every application table's records except `users` and
`locations`. It creates and verifies a timestamped backup before deletion and
requires the explicit `--confirm` flag. The database schema remains in place.

For the deployed database, first update the checkout and temporarily prevent
staff from using the app while the reset runs. In a PythonAnywhere Bash
console, run:

```bash
cd ~/iskcon-book-inventory
git pull
~/.virtualenvs/iskcon-book-inventory/bin/python reset_data.py \
  --database ~/iskcon-book-inventory-data/inventory.db \
  --backup-dir ~/inventory-backups \
  --confirm
```

Verify the backup path and preserved user/location counts in the output, then
reload the web app. The command uses the explicit deployed database path so it
does not accidentally clear a checkout-local database.

## Notes

- The free tier is intended for small projects and has storage, CPU, outbound
  network, and availability limits. Check PythonAnywhere's current free-account
  limits before relying on it for operational inventory.
- Keep a separate, regular backup of `inventory.db`; persistence on the host is
  not a backup.
- On a fresh database, the app creates demo users with known example passwords.
  Replace those credentials before allowing real users to access the app.
