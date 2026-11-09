# PHP Backend Setup — Ratholes Feature

The bot's `cogs/ratholes.py` needs 4 new PHP endpoints and 1 MySQL table
on your existing `t-doc.co.za/discord/` backend. Drop-in files styled to
match your existing `db.php` + `dino_feed.php` pattern.

---

## 1. MySQL table

Run this once against the same database your other endpoints already use:

```sql
CREATE TABLE IF NOT EXISTS ratholes (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    server       VARCHAR(16)  NOT NULL,
    rathole_name VARCHAR(255) NOT NULL,
    description  TEXT         NULL,
    lat          VARCHAR(32)  NULL,
    lon          VARCHAR(32)  NULL,
    image_url    VARCHAR(1000) NULL,
    created_by   VARCHAR(64)  NULL,
    created_at   TIMESTAMP    DEFAULT CURRENT_TIMESTAMP,
    updated_at   TIMESTAMP    DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_server_name (server, rathole_name),
    INDEX idx_server (server)
);
```

The `UNIQUE KEY (server, rathole_name)` lets `/rathole_edit` and
`/rathole_delete` target a rathole by (server, name) without needing IDs.

### If you already created the table without lat/lon

Run this **migration** to add the two new columns to your existing table:

```sql
ALTER TABLE ratholes
    ADD COLUMN lat VARCHAR(32) NULL AFTER description,
    ADD COLUMN lon VARCHAR(32) NULL AFTER lat;
```

`lat` / `lon` are stored as strings so users can enter them however
they like (e.g. `"45.6"`, `"45.62 N"`) without validation pain.

---

## 2. PHP endpoints

All four files use your existing `db.php` and the same
`$_GET['key']` check as your other endpoints. Just drop them into
`/discord/` next to `dino_feed.php` etc.

### `/discord/ratholes.php`

```php
<?php
include 'db.php';

if ($_GET['key'] != 'SUPER_SECRET_KEY') {
    die();
}

$server = mysqli_real_escape_string($conn, $_GET['server'] ?? '');

$result = $conn->query("
    SELECT id, server, rathole_name, zone, description, lat, lon,
           image_url, created_by, created_at
    FROM ratholes
    WHERE server = '$server'
    ORDER BY rathole_name ASC
");

$out = [];
while ($row = $result->fetch_assoc()) {
    $out[] = $row;
}

echo json_encode($out);
?>
```

### `/discord/add_rathole.php`

```php
<?php
include 'db.php';

if ($_GET['key'] != 'SUPER_SECRET_KEY') {
    die();
}

$server       = mysqli_real_escape_string($conn, $_GET['server']       ?? '');
$name         = mysqli_real_escape_string($conn, $_GET['rathole_name'] ?? '');
$zone         = mysqli_real_escape_string($conn, $_GET['zone']         ?? '');
$description  = mysqli_real_escape_string($conn, $_GET['description']  ?? '');
$lat          = mysqli_real_escape_string($conn, $_GET['lat']          ?? '');
$lon          = mysqli_real_escape_string($conn, $_GET['lon']          ?? '');
$image_url    = mysqli_real_escape_string($conn, $_GET['image_url']    ?? '');
$created_by   = mysqli_real_escape_string($conn, $_GET['created_by']   ?? '');

if ($server === '' || $name === '') {
    echo json_encode(['error' => 'missing server or name']);
    exit;
}

// If image_url is empty on an update, keep whatever value already exists.
$image_expr = $image_url === ''
    ? "COALESCE(image_url, '')"
    : "'$image_url'";

$conn->query("
    INSERT INTO ratholes
        (server, rathole_name, zone, description, lat, lon, image_url, created_by)
    VALUES
        ('$server', '$name', '$zone', '$description', '$lat', '$lon', '$image_url', '$created_by')
    ON DUPLICATE KEY UPDATE
        zone        = '$zone',
        description = '$description',
        lat         = '$lat',
        lon         = '$lon',
        image_url   = $image_expr,
        updated_at  = CURRENT_TIMESTAMP
");

echo json_encode(['ok' => true]);
?>
```

### `/discord/update_rathole.php`

```php
<?php
include 'db.php';

if ($_GET['key'] != 'SUPER_SECRET_KEY') {
    die();
}

$server = mysqli_real_escape_string($conn, $_GET['server']       ?? '');
$name   = mysqli_real_escape_string($conn, $_GET['rathole_name'] ?? '');

if ($server === '' || $name === '') {
    echo json_encode(['error' => 'missing server or name']);
    exit;
}

$sets = [];

foreach (['zone', 'description', 'lat', 'lon', 'image_url'] as $field) {
    if (array_key_exists($field, $_GET)) {
        $value = mysqli_real_escape_string($conn, $_GET[$field]);
        $sets[] = "$field = '$value'";
    }
}

if (empty($sets)) {
    echo json_encode(['ok' => true, 'noop' => true]);
    exit;
}

$sql = "UPDATE ratholes SET " . implode(', ', $sets) .
       " WHERE server = '$server' AND rathole_name = '$name'";

$conn->query($sql);

echo json_encode(['ok' => true]);
?>
```

### `/discord/delete_rathole.php`

```php
<?php
include 'db.php';

if ($_GET['key'] != 'SUPER_SECRET_KEY') {
    die();
}

$server = mysqli_real_escape_string($conn, $_GET['server']       ?? '');
$name   = mysqli_real_escape_string($conn, $_GET['rathole_name'] ?? '');

if ($server === '' || $name === '') {
    echo json_encode(['error' => 'missing server or name']);
    exit;
}

$conn->query("
    DELETE FROM ratholes
    WHERE server = '$server' AND rathole_name = '$name'
");

echo json_encode(['ok' => true]);
?>
```

### `/discord/upload_rathole_image.php`

Receives a multipart file upload from the bot and writes it to
`/discord/ratholes/`. Also updates the row's `image_url` so the browse
view immediately shows the new picture. Returns `{ "ok": true, "url": "..." }`.

```php
<?php
include 'db.php';
header('Content-Type: application/json');

if ($_GET['key'] != 'SUPER_SECRET_KEY') {
    die();
}

$server = $_GET['server']       ?? '';
$name   = $_GET['rathole_name'] ?? '';

if ($server === '' || $name === '') {
    echo json_encode(['error' => 'missing server or name']);
    exit;
}
if (!isset($_FILES['file']) || $_FILES['file']['error'] !== UPLOAD_ERR_OK) {
    echo json_encode(['error' => 'no file uploaded']);
    exit;
}

// Make sure the folder exists.
$upload_dir = __DIR__ . '/ratholes/';
if (!is_dir($upload_dir)) {
    mkdir($upload_dir, 0755, true);
}

// Only allow common image extensions.
$original = $_FILES['file']['name'];
$ext = strtolower(pathinfo($original, PATHINFO_EXTENSION));
$allowed = ['png', 'jpg', 'jpeg', 'gif', 'webp'];
if (!in_array($ext, $allowed, true)) {
    echo json_encode(['error' => 'unsupported extension']);
    exit;
}

// Build a safe unique filename: <server>_<name>_<timestamp>.<ext>
$slug = preg_replace('/[^a-zA-Z0-9_-]/', '_', $server . '_' . $name);
$filename = $slug . '_' . time() . '.' . $ext;
$dest = $upload_dir . $filename;

if (!move_uploaded_file($_FILES['file']['tmp_name'], $dest)) {
    echo json_encode(['error' => 'move failed']);
    exit;
}

$public_url = 'https://www.t-doc.co.za/discord/ratholes/' . $filename;

// Update the DB row so the bot's next fetch shows the image.
$server_safe = mysqli_real_escape_string($conn, $server);
$name_safe   = mysqli_real_escape_string($conn, $name);
$url_safe    = mysqli_real_escape_string($conn, $public_url);

$conn->query("
    UPDATE ratholes
    SET image_url = '$url_safe'
    WHERE server = '$server_safe' AND rathole_name = '$name_safe'
");

echo json_encode(['ok' => true, 'url' => $public_url]);
?>
```

### Create the storage folder

Manually create the folder once (or let the PHP endpoint auto-create on the first upload):

```
/discord/ratholes/
```

Make sure the folder is writable by the PHP process (usually `755` and owned by the web user).

Optional but recommended — drop this `.htaccess` inside `/discord/ratholes/` to disallow PHP execution from that folder:

```apache
# /discord/ratholes/.htaccess
<FilesMatch "\.(?i:php|phtml|phar)$">
    Require all denied
</FilesMatch>
Options -Indexes
```

That way even if someone tricks you into uploading a `.php` file, it can't be executed.

---

## 3. Test manually

After uploading, hit each endpoint from a browser (replace with your real key if different):

```
https://www.t-doc.co.za/discord/add_rathole.php?key=SUPER_SECRET_KEY&server=2491&rathole_name=Test&description=browser+test
```

Should return:
```json
{"ok":true}
```

Then confirm the row exists:
```
https://www.t-doc.co.za/discord/ratholes.php?key=SUPER_SECRET_KEY&server=2491
```

Should return an array with the "Test" row.

---

## 4. Usage in Discord

The bot has **no** `/rathole_*` slash commands. Everything is done from the
Ratholes button on the server menu.

1. `/oao_dashboard` -> pick a server -> **Ratholes**
2. Click **Add Rathole** -> modal (name + description) -> submit ->
   bot immediately asks: "Post an image in this channel within 90s..."
3. Drop a PNG/JPG in that channel. The bot re-uploads it to
   `/discord/ratholes/<server>_<name>_<timestamp>.<ext>` on your PHP
   backend and stores the permanent URL in the `image_url` column.
4. **Upload Image** button -> pick an existing rathole -> drop a file
   the same way to replace or add its image.

## Image lifetime

Images now live under your own domain (`t-doc.co.za/discord/ratholes/`),
so they never expire the way Discord CDN URLs can. No maintenance needed.


---

# TP Check (new)

Per-server named teleport points with a category and description, plus a
loose text search from the bot.

## Schema

```sql
CREATE TABLE IF NOT EXISTS tp_check (
    id INT AUTO_INCREMENT PRIMARY KEY,
    server VARCHAR(32) NOT NULL,
    tp_name VARCHAR(100) NOT NULL,
    category VARCHAR(64) NOT NULL DEFAULT '',
    description TEXT,
    created_by VARCHAR(64) NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uniq_server_tp (server, tp_name)
);
```

## `/discord/tp_check.php` — list

```php
<?php
include 'db.php';
if ($_GET['key'] != 'SUPER_SECRET_KEY') { die(); }
$server = mysqli_real_escape_string($conn, $_GET['server'] ?? '');
$result = $conn->query("
    SELECT id, server, tp_name, category, zone, description, created_by, created_at
    FROM tp_check
    WHERE server = '$server'
    ORDER BY category ASC, tp_name ASC
");
$out = [];
while ($row = $result->fetch_assoc()) { $out[] = $row; }
echo json_encode($out);
?>
```

## `/discord/add_tp_check.php`

```php
<?php
include 'db.php';
if ($_GET['key'] != 'SUPER_SECRET_KEY') { die(); }
$server      = mysqli_real_escape_string($conn, $_GET['server']      ?? '');
$name        = mysqli_real_escape_string($conn, $_GET['tp_name']     ?? '');
$category    = mysqli_real_escape_string($conn, $_GET['category']    ?? '');
$zone        = mysqli_real_escape_string($conn, $_GET['zone']        ?? '');
$description = mysqli_real_escape_string($conn, $_GET['description'] ?? '');
$created_by  = mysqli_real_escape_string($conn, $_GET['created_by']  ?? '');
if ($server === '' || $name === '') {
    echo json_encode(['error' => 'missing server or tp_name']); exit;
}
$conn->query("
    INSERT INTO tp_check (server, tp_name, category, zone, description, created_by)
    VALUES ('$server', '$name', '$category', '$zone', '$description', '$created_by')
    ON DUPLICATE KEY UPDATE
        category    = '$category',
        zone        = '$zone',
        description = '$description',
        updated_at  = CURRENT_TIMESTAMP
");
echo json_encode(['ok' => true]);
?>
```

## `/discord/update_tp_check.php`

```php
<?php
include 'db.php';
if ($_GET['key'] != 'SUPER_SECRET_KEY') { die(); }
$server = mysqli_real_escape_string($conn, $_GET['server']  ?? '');
$name   = mysqli_real_escape_string($conn, $_GET['tp_name'] ?? '');
if ($server === '' || $name === '') {
    echo json_encode(['error' => 'missing server or tp_name']); exit;
}
$sets = [];
foreach (['category', 'zone', 'description'] as $field) {
    if (array_key_exists($field, $_GET)) {
        $v = mysqli_real_escape_string($conn, $_GET[$field]);
        $sets[] = "$field = '$v'";
    }
}
if (empty($sets)) { echo json_encode(['ok' => true, 'noop' => true]); exit; }
$sql = "UPDATE tp_check SET " . implode(', ', $sets) .
       " WHERE server = '$server' AND tp_name = '$name'";
$conn->query($sql);
echo json_encode(['ok' => true]);
?>
```

## `/discord/delete_tp_check.php`

```php
<?php
include 'db.php';
if ($_GET['key'] != 'SUPER_SECRET_KEY') { die(); }
$server = mysqli_real_escape_string($conn, $_GET['server']  ?? '');
$name   = mysqli_real_escape_string($conn, $_GET['tp_name'] ?? '');
if ($server === '' || $name === '') {
    echo json_encode(['error' => 'missing server or tp_name']); exit;
}
$conn->query("DELETE FROM tp_check WHERE server = '$server' AND tp_name = '$name'");
echo json_encode(['ok' => true]);
?>
```

---

# Zones (new)

Per-server list of zones. Every "zone" field in the bot (Generators subzone,
Dino Feed, Spam Zones, Ratholes, TP Check) is now a dropdown filled from this
list. Manage it from **Server menu -> Zones**.

## Step 1 — SQL (run once)

```sql
CREATE TABLE IF NOT EXISTS zones (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    server     VARCHAR(32)  NOT NULL,
    zone_name  VARCHAR(100) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uniq_server_zone (server, zone_name)
);

-- New "zone" column on the tables that didn't have one yet.
ALTER TABLE ratholes  ADD COLUMN zone VARCHAR(100) NOT NULL DEFAULT '' AFTER rathole_name;
ALTER TABLE tp_check  ADD COLUMN zone VARCHAR(100) NOT NULL DEFAULT '' AFTER category;
ALTER TABLE dino_feed ADD COLUMN zone VARCHAR(100) NOT NULL DEFAULT '' AFTER tp_name;
```

> If your dino-feed table has a different name, change `dino_feed` above.
> Generators already use `subzone`, Spam Zones already use `zone_name` — no change.

Optional: seed zones from what you already typed in the past, so nothing
needs re-entering:

```sql
INSERT IGNORE INTO zones (server, zone_name)
SELECT DISTINCT server, subzone FROM generators WHERE subzone <> '';
INSERT IGNORE INTO zones (server, zone_name)
SELECT DISTINCT server, zone_name FROM spam_zones WHERE zone_name <> '';
```

## Step 2 — update the ratholes + TP Check PHP files

Re-upload `ratholes.php`, `add_rathole.php`, `update_rathole.php`,
`tp_check.php`, `add_tp_check.php`, `update_tp_check.php` from the sections
above — they now read/write the `zone` field.

## Step 3 — update your existing dino feed PHP files

The bot now also sends `zone` to these. In each file, add the `zone` field:

* `dino_feed.php` — include `zone` in the `SELECT` column list (or use `SELECT *`).
* `add_dino_feed.php` — read it and insert it:
  ```php
  $zone = mysqli_real_escape_string($conn, $_GET['zone'] ?? '');
  // INSERT INTO dino_feed (server, tp_name, zone) VALUES ('$server', '$tp_name', '$zone')
  ```
* `update_dino_feed.php` — same, and add `zone = '$zone'` to the `UPDATE ... SET`.

## `/discord/zones.php` — list

```php
<?php
include 'db.php';
if ($_GET['key'] != 'SUPER_SECRET_KEY') { die(); }
$server = mysqli_real_escape_string($conn, $_GET['server'] ?? '');
$result = $conn->query("
    SELECT id, server, zone_name
    FROM zones
    WHERE server = '$server'
    ORDER BY zone_name ASC
");
$out = [];
while ($row = $result->fetch_assoc()) { $out[] = $row; }
echo json_encode($out);
?>
```

## `/discord/add_zone.php`

```php
<?php
include 'db.php';
if ($_GET['key'] != 'SUPER_SECRET_KEY') { die(); }
$server = mysqli_real_escape_string($conn, $_GET['server']    ?? '');
$name   = mysqli_real_escape_string($conn, trim($_GET['zone_name'] ?? ''));
if ($server === '' || $name === '') {
    echo json_encode(['error' => 'missing server or zone_name']); exit;
}
$conn->query("INSERT IGNORE INTO zones (server, zone_name) VALUES ('$server', '$name')");
echo json_encode(['ok' => true]);
?>
```

## `/discord/update_zone.php` — rename (also renames it everywhere it's used)

```php
<?php
include 'db.php';
if ($_GET['key'] != 'SUPER_SECRET_KEY') { die(); }
$id     = intval($_GET['id'] ?? 0);
$server = mysqli_real_escape_string($conn, $_GET['server']    ?? '');
$name   = mysqli_real_escape_string($conn, trim($_GET['zone_name'] ?? ''));
if ($id <= 0 || $name === '') {
    echo json_encode(['error' => 'missing id or zone_name']); exit;
}
$res = $conn->query("SELECT server, zone_name FROM zones WHERE id = $id");
$old = $res ? $res->fetch_assoc() : null;
if (!$old) { echo json_encode(['error' => 'zone not found']); exit; }
$srv     = mysqli_real_escape_string($conn, $old['server']);
$oldName = mysqli_real_escape_string($conn, $old['zone_name']);

$conn->query("UPDATE zones SET zone_name = '$name' WHERE id = $id");

// Keep existing records pointing at the renamed zone.
$cascade = [
    "UPDATE generators SET subzone   = '$name' WHERE server = '$srv' AND subzone   = '$oldName'",
    "UPDATE spam_zones SET zone_name = '$name' WHERE server = '$srv' AND zone_name = '$oldName'",
    "UPDATE ratholes   SET zone      = '$name' WHERE server = '$srv' AND zone      = '$oldName'",
    "UPDATE tp_check   SET zone      = '$name' WHERE server = '$srv' AND zone      = '$oldName'",
    "UPDATE dino_feed  SET zone      = '$name' WHERE server = '$srv' AND zone      = '$oldName'",
];
foreach ($cascade as $sql) {
    try { $conn->query($sql); } catch (Throwable $e) { /* table name differs - skip */ }
}
echo json_encode(['ok' => true]);
?>
```

> Rename the tables in `$cascade` if yours are called something else.

## `/discord/delete_zone.php`

```php
<?php
include 'db.php';
if ($_GET['key'] != 'SUPER_SECRET_KEY') { die(); }
$id = intval($_GET['id'] ?? 0);
if ($id <= 0) { echo json_encode(['error' => 'missing id']); exit; }
$conn->query("DELETE FROM zones WHERE id = $id");
echo json_encode(['ok' => true]);
?>
```

Deleting a zone does NOT delete records that used it — they keep the old
zone text; it just disappears from the dropdowns.

## Test manually

```
https://www.t-doc.co.za/discord/add_zone.php?key=SUPER_SECRET_KEY&server=2491&zone_name=North
https://www.t-doc.co.za/discord/zones.php?key=SUPER_SECRET_KEY&server=2491
```
