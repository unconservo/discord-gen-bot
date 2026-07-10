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
    SELECT id, server, rathole_name, description, image_url, created_by, created_at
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
$image_url    = mysqli_real_escape_string($conn, $_GET['image_url']    ?? '');
$created_by   = mysqli_real_escape_string($conn, $_GET['created_by']   ?? '');

if ($server === '' || $name === '') {
    echo json_encode(['error' => 'missing server or name']);
    exit;
}

// If image_url is empty, keep whatever value already exists on an update.
$image_expr = $image_url === ''
    ? "COALESCE(image_url, '')"
    : "'$image_url'";

$conn->query("
    INSERT INTO ratholes
        (server, rathole_name, description, image_url, created_by)
    VALUES
        ('$server', '$name', '$description', '$image_url', '$created_by')
    ON DUPLICATE KEY UPDATE
        description = '$description',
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

if (array_key_exists('description', $_GET)) {
    $description = mysqli_real_escape_string($conn, $_GET['description']);
    $sets[] = "description = '$description'";
}
if (array_key_exists('image_url', $_GET)) {
    $image_url = mysqli_real_escape_string($conn, $_GET['image_url']);
    $sets[] = "image_url = '$image_url'";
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

- `/rathole_add server:2491 name:"Blue Ob" description:"Behind the rock next to swamp" image:<attach a screenshot>`
- `/rathole_edit server:2491 name:"Blue Ob" image:<new screenshot>`
- `/rathole_delete server:2491 name:"Blue Ob"`
- **Server menu → Ratholes button** → paginated view of all ratholes for that server, with images embedded.

## Notes on image persistence

Discord attachment URLs are signed and can expire after ~24h if they are
never re-embedded by a bot. Because the bot re-embeds them on every view
(via `embed.set_image(url=...)`), Discord auto-renews them and they stay
usable in practice. If you ever need bullet-proof image storage, consider:

- Re-uploading the attachment to a dedicated "rathole storage" Discord
  channel and storing the resulting message id, then fetching that
  message and reading its attachment URL on demand, OR
- Uploading to an external host (Imgur, S3, Cloudinary) and storing that
  URL instead.

Both are drop-in additions later — no schema change needed.
