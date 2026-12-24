<?php

require_once __DIR__ . "/config.php";
require_once __DIR__ . "/bridge_auth.php";

header("Content-Type: application/json; charset=utf-8");
require_bridge_auth($BRIDGE_TOKEN);

$stmt = $pdo->query("
    SELECT
        id,
        sepay_id,
        transfer_amount,
        transfer_content,
        reference_code,
        transaction_date
    FROM transactions
    WHERE status = 'pending'
    ORDER BY id ASC
    LIMIT 20
");

$transactions = $stmt->fetchAll(PDO::FETCH_ASSOC);
foreach ($transactions as &$transaction) {
    $transaction["id"] = (int) $transaction["id"];
}
unset($transaction);

echo json_encode($transactions, JSON_UNESCAPED_UNICODE);
