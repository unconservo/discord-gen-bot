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
    SELECT id, server, rathole_name, description, lat, lon,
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
        (server, rathole_name, description, lat, lon, image_url, created_by)
    VALUES
        ('$server', '$name', '$description', '$lat', '$lon', '$image_url', '$created_by')
    ON DUPLICATE KEY UPDATE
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

foreach (['description', 'lat', 'lon', 'image_url'] as $field) {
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
    SELECT id, server, tp_name, category, description, created_by, created_at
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
$description = mysqli_real_escape_string($conn, $_GET['description'] ?? '');
$created_by  = mysqli_real_escape_string($conn, $_GET['created_by']  ?? '');
if ($server === '' || $name === '') {
    echo json_encode(['error' => 'missing server or tp_name']); exit;
}
$conn->query("
    INSERT INTO tp_check (server, tp_name, category, description, created_by)
    VALUES ('$server', '$name', '$category', '$description', '$created_by')
    ON DUPLICATE KEY UPDATE
        category    = '$category',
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
foreach (['category', 'description'] as $field) {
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
