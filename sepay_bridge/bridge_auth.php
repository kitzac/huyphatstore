<?php

function require_bridge_auth($bridge_token)
{
    $auth = $_SERVER["HTTP_AUTHORIZATION"]
        ?? $_SERVER["REDIRECT_HTTP_AUTHORIZATION"]
        ?? "";
    $bridge_header = $_SERVER["HTTP_X_BRIDGE_TOKEN"] ?? "";

    if (($auth === "" || $bridge_header === "")
        && function_exists("getallheaders")) {
        foreach (getallheaders() as $name => $value) {
            $normalized_name = strtolower($name);
            if ($auth === "" && $normalized_name === "authorization") {
                $auth = $value;
            } elseif ($bridge_header === "" && $normalized_name === "x-bridge-token") {
                $bridge_header = $value;
            }
        }
    }

    if (!is_string($bridge_token) || $bridge_token === ""
        || (!hash_equals("Bearer " . $bridge_token, trim((string) $auth))
            && !hash_equals($bridge_token, trim((string) $bridge_header)))) {
        http_response_code(401);
        echo json_encode(["error" => "Unauthorized"]);
        exit;
    }
}
