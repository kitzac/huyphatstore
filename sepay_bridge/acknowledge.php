<?php

require_once __DIR__ . "/config.php";
require_once __DIR__ . "/bridge_auth.php";

header("Content-Type: application/json; charset=utf-8");
require_bridge_auth($BRIDGE_TOKEN);

$data = json_decode(file_get_contents("php://input"), true);
$id = filter_var($data["id"] ?? null, FILTER_VALIDATE_INT);

if ($id === false || $id === null || $id <= 0) {
    http_response_code(400);
    echo json_encode(["success" => false]);
    exit;
}

$stmt = $pdo->prepare("
    UPDATE transactions
    SET status = 'processed', processed_at = NOW()
    WHERE id = ? AND status = 'pending'
");
$stmt->execute([$id]);

$success = $stmt->rowCount() > 0;
if (!$success) {
    $stmt = $pdo->prepare("SELECT status FROM transactions WHERE id = ?");
    $stmt->execute([$id]);
    $success = $stmt->fetchColumn() === "processed";
}

if (!$success) {
    http_response_code(404);
}
echo json_encode(["success" => $success]);
