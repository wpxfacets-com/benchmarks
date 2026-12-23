<?php
/**
 * Minimal local control-plane stub strictly for the isolated XFT-77 benchmark.
 *
 * Implements the exact JSON contracts validated by XFacets 0.2.x and issues real
 * Ed25519 v3 entitlement tokens accepted by unmodified es-gateway 0.28.x.
 * NEVER use in production.
 */

declare(strict_types=1);

header('Content-Type: application/json; charset=utf-8');

$cacheServerId = (int) (getenv('BENCH_CACHE_SERVER_ID') ?: '9999');
$gatewayUrl    = (string) (getenv('BENCH_GATEWAY_URL') ?: 'https://bench-es.wpxfacets.com');
$keyId         = (string) (getenv('BENCH_ED25519_KID') ?: 'bench-2026-12');
$privKeyPath   = (string) (getenv('BENCH_ED25519_PRIV_PATH') ?: '/etc/bench-tls/ed25519-private.b64');
$statePath     = (string) (getenv('BENCH_CP_STATE_PATH') ?: '/var/lib/bench-cp/state.json');
$productLimit  = (int) (getenv('BENCH_PRODUCT_LIMIT') ?: '300000');

function bench_json(int $status, array $body): never {
    http_response_code($status);
    echo json_encode($body, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
    exit;
}

function bench_b64url(string $bin): string {
    return rtrim(strtr(base64_encode($bin), '+/', '-_'), '=');
}

function bench_canonical_json(array $data): string {
    $sort = static function (&$value) use (&$sort): void {
        if (!is_array($value) || array_is_list($value)) {
            return;
        }
        ksort($value, SORT_STRING);
        foreach ($value as &$item) {
            if (is_array($item)) {
                $sort($item);
            }
        }
        unset($item);
    };
    $sort($data);
    return json_encode($data, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
}

function bench_load_state(string $path): array {
    if (is_file($path)) {
        $decoded = json_decode((string) file_get_contents($path), true);
        if (is_array($decoded)) {
            return $decoded;
        }
    }
    return [
        'revision'                    => 1,
        'slot'                        => 1,
        'installation_id'             => '',
        'site_url'                    => '',
        'connection_state'            => 'unassigned',
        'requires_full_sync'          => true,
        'index_mode'                  => 'language_partitions_v1',
        'committed_manifest_revision' => null,
        'quota_revision'              => 1,
    ];
}

function bench_save_state(string $path, array $state): void {
    $dir = dirname($path);
    if (!is_dir($dir)) {
        mkdir($dir, 0770, true);
    }
    file_put_contents($path, json_encode($state, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES), LOCK_EX);
}

function bench_assignment_payload(array $state, int $cacheServerId): array {
    $slot    = (int) $state['slot'];
    $isMain  = (1 === $slot);
    $product = sprintf('xfs-%d-slot-%d-products', $cacheServerId, $slot);
    return [
        'schema_version'              => 1,
        'assignment_revision'         => (int) $state['revision'],
        'cache_server_id'             => $cacheServerId,
        'slot'                        => $slot,
        'role'                        => $isMain ? 'main' : 'secondary',
        'label'                       => $isMain ? 'Main' : ('Secondary ' . ($slot - 1)),
        'product_index'               => $product,
        'analytics_index'             => $isMain ? ($product . '-search-analytics-v1') : null,
        'analytics_eligible'          => $isMain,
        'requires_full_sync'          => (bool) $state['requires_full_sync'],
        'index_mode'                  => 'language_partitions_v1',
        'committed_manifest_revision' => $state['committed_manifest_revision'],
    ];
}

function bench_sign_entitlement(
    array $state,
    int $cacheServerId,
    string $keyId,
    string $privKeyPath,
    int $productLimit,
    string $rawInstallationId
): array {
    $secretKey = base64_decode(trim((string) file_get_contents($privKeyPath)), true);
    if (!is_string($secretKey) || SODIUM_CRYPTO_SIGN_SECRETKEYBYTES !== strlen($secretKey)) {
        bench_json(500, ['code' => 'missing_signing_key', 'message' => 'Benchmark signing key unavailable.']);
    }

    $now = time();
    $exp = $now + 300;
    $installationHash = bench_b64url(hash('sha256', $rawInstallationId, true));
    $jti = bench_b64url(random_bytes(16));

    $header = [
        'alg' => 'EdDSA',
        'kid' => $keyId,
        'typ' => 'XFS-ENTITLEMENT',
        'v'   => 3,
    ];
    $claims = [
        'aud'                         => 'xfs-es-gateway',
        'cache_server_id'             => $cacheServerId,
        'capabilities'                => [
            'analytics'              => false,
            'analytics_read_main'    => true,
            'language_partitions_v1' => true,
            'products'               => true,
        ],
        'committed_manifest_revision' => $state['committed_manifest_revision'],
        'exp'                         => $exp,
        'iat'                         => $now,
        'index_mode'                  => 'language_partitions_v1',
        'installation_id'             => $installationHash,
        'iss'                         => 'https://wpxfacets.com',
        'jti'                         => $jti,
        'nbf'                         => $now,
        'product_limit'               => $productLimit,
        'revision'                    => (int) $state['revision'],
        'slot'                        => (int) $state['slot'],
        'sub'                         => 'installation:' . $installationHash,
        'v'                           => 3,
    ];

    $hSeg = bench_b64url(bench_canonical_json($header));
    $cSeg = bench_b64url(bench_canonical_json($claims));
    $sig  = sodium_crypto_sign_detached($hSeg . '.' . $cSeg, $secretKey);
    $token = $hSeg . '.' . $cSeg . '.' . bench_b64url($sig);

    return [
        'token'      => $token,
        'expires_at' => $exp,
    ];
}

$method = strtoupper((string) ($_SERVER['REQUEST_METHOD'] ?? 'GET'));
$uri    = (string) parse_url((string) ($_SERVER['REQUEST_URI'] ?? '/'), PHP_URL_PATH);
$prefix = '/wp-json/xfacets/v1.0';
$route  = str_starts_with($uri, $prefix) ? substr($uri, strlen($prefix)) : $uri;
$route  = '/' . ltrim($route, '/');

$rawBody = (string) file_get_contents('php://input');
$body    = '' !== $rawBody ? (json_decode($rawBody, true) ?: []) : [];
$state   = bench_load_state($statePath);

if ('/healthz' === $route) {
    bench_json(200, ['ok' => true, 'service' => 'xft77-bench-cp-stub']);
}

if ('GET' === $method && '/subscriptions' === $route) {
    bench_json(200, [
        'active'               => true,
        'status'               => 'active',
        'plan'                 => 'grow',
        'max_indexed_products' => $productLimit,
    ]);
}

if ('GET' === $method && '/index-slots' === $route) {
    $slots = [
        [
            'slot'                        => 1,
            'role'                        => 'main',
            'label'                       => 'Main',
            'site_url'                    => (string) $state['site_url'],
            'connection_state'            => (string) $state['connection_state'],
            'analytics_eligible'          => true,
            'index_mode'                  => 'language_partitions_v1',
            'committed_manifest_revision' => $state['committed_manifest_revision'],
        ],
        [
            'slot'                        => 2,
            'role'                        => 'secondary',
            'label'                       => 'Secondary 1',
            'site_url'                    => '',
            'connection_state'            => 'unassigned',
            'analytics_eligible'          => false,
            'index_mode'                  => 'language_partitions_v1',
            'committed_manifest_revision' => null,
        ],
        [
            'slot'                        => 3,
            'role'                        => 'secondary',
            'label'                       => 'Secondary 2',
            'site_url'                    => '',
            'connection_state'            => 'unassigned',
            'analytics_eligible'          => false,
            'index_mode'                  => 'language_partitions_v1',
            'committed_manifest_revision' => null,
        ],
    ];
    bench_json(200, [
        'schema_version'       => 1,
        'max_slots'            => 3,
        'revision'             => (int) $state['revision'],
        'slots'                => $slots,
        'search_analytics_dpa' => [
            'status'     => 'unavailable',
            'version'    => null,
            'accept_url' => 'https://bench-cp.wpxfacets.com/dpa',
        ],
    ]);
}

if ('POST' === $method && '/index-slots/claim' === $route) {
    $state['revision']           = max(1, (int) $state['revision']) + 1;
    $state['slot']               = (int) ($body['slot'] ?? 1);
    $state['installation_id']    = (string) ($body['installation_id'] ?? 'bench-installation');
    $state['site_url']           = (string) ($body['site_url'] ?? 'http://127.0.0.1:18080/');
    $state['connection_state']   = 'sync_required';
    $state['requires_full_sync'] = true;
    $state['committed_manifest_revision'] = null;
    bench_save_state($statePath, $state);
    bench_json(200, bench_assignment_payload($state, $cacheServerId));
}

if ('POST' === $method && '/index-slots/mode' === $route) {
    $state['revision']   = (int) $state['revision'] + 1;
    $state['index_mode'] = 'language_partitions_v1';
    bench_save_state($statePath, $state);
    bench_json(200, bench_assignment_payload($state, $cacheServerId));
}

if ('POST' === $method && '/index-slots/connected' === $route) {
    $manifest = isset($body['committed_manifest_revision']) && is_int($body['committed_manifest_revision'])
        ? $body['committed_manifest_revision']
        : null;
    $state['revision']                    = (int) $state['revision'] + 1;
    $state['connection_state']            = 'connected';
    $state['requires_full_sync']          = false;
    $state['committed_manifest_revision'] = $manifest;
    bench_save_state($statePath, $state);
    bench_json(200, bench_assignment_payload($state, $cacheServerId));
}

if ('POST' === $method && '/index-slots/reset-product' === $route) {
    $rawInstallId = (string) ($body['installation_id'] ?? $state['installation_id'] ?: 'bench-installation');
    $state['revision']                    = (int) $state['revision'] + 1;
    $state['connection_state']            = 'sync_required';
    $state['requires_full_sync']          = true;
    $state['committed_manifest_revision'] = null;
    bench_save_state($statePath, $state);

    // Forward reset to the local es-gateway using a fresh signed token.
    $signed = bench_sign_entitlement($state, $cacheServerId, $keyId, $privKeyPath, $productLimit, $rawInstallId);
    $ch = curl_init($gatewayUrl . '/api/v1/sync/reset');
    curl_setopt_array($ch, [
        CURLOPT_POST           => true,
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_TIMEOUT        => 30,
        CURLOPT_CAINFO         => '/etc/bench-tls/ca-bundle.pem',
        CURLOPT_HTTPHEADER     => [
            'Content-Type: application/json',
            'Accept: application/json',
            'Authorization: Bearer ' . $signed['token'],
        ],
        CURLOPT_POSTFIELDS     => json_encode([
            'schema_version' => 1,
            'confirmation'   => 'reset_product_index_v1',
        ]),
    ]);
    $respBody = curl_exec($ch);
    $httpCode = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    if ($httpCode < 200 || $httpCode >= 300) {
        bench_json(502, [
            'code'    => 'gateway_reset_failed',
            'message' => 'Gateway reset returned HTTP ' . $httpCode . ': ' . (string) $respBody,
        ]);
    }

    bench_json(200, bench_assignment_payload($state, $cacheServerId));
}

if ('POST' === $method && '/index-slots/quota' === $route) {
    $op = (string) ($body['operation'] ?? 'full_sync');
    $state['quota_revision'] = max(1, (int) ($state['quota_revision'] ?? 1)) + 1;
    bench_save_state($statePath, $state);
    bench_json(200, [
        'schema_version'        => 1,
        'quota_revision'        => (int) $state['quota_revision'],
        'assignment_revision'   => (int) $state['revision'],
        'slot'                  => (int) $state['slot'],
        'operation'             => $op,
        'limited'               => true,
        'total_limit'           => $productLimit,
        'used_total'            => 0,
        'slot_used'             => 0,
        'other_slots_committed' => 0,
        'slot_capacity'         => $productLimit,
        'available_additions'   => $productLimit,
        'over_limit'            => false,
        'lease_expires_gmt'     => gmdate('Y-m-d H:i:s', time() + 3600),
    ]);
}

if ('POST' === $method && '/index-slots/entitlement' === $route) {
    $rawInstallId = (string) ($body['installation_id'] ?? $state['installation_id'] ?: 'bench-installation');
    $signed = bench_sign_entitlement($state, $cacheServerId, $keyId, $privKeyPath, $productLimit, $rawInstallId);
    bench_json(200, [
        'contract_version' => 3,
        'token_type'       => 'Bearer',
        'expires_in'       => 300,
        'expires_at'       => $signed['expires_at'],
        'gateway_url'      => $gatewayUrl,
        'token'            => $signed['token'],
    ]);
}

if ('POST' === $method && '/index-slots/semantic-search-consent' === $route) {
    $resp = [
        'schema_version'      => 1,
        'assignment_revision' => (int) $state['revision'],
        'consent_revision'    => 0,
        'enabled'             => false,
    ];
    if (!empty($body['include_availability'])) {
        $resp['available_to_enable'] = false;
    }
    bench_json(200, $resp);
}

bench_json(404, ['code' => 'route_not_found', 'message' => 'Unknown benchmark control-plane route: ' . $route]);
