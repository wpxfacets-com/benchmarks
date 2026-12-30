<?php
/**
 * Must-use bridge strictly for the isolated XFT-77 benchmark environment.
 *
 * 1. Points XFacets' control-plane client to the local TLS benchmark stub.
 * 2. Trusts the ephemeral local CA bundle without disabling TLS verification.
 * 3. Lifts XFacets' per-IP rate limiter for single-client benchmark load generation
 *    (explicitly disclosed in methodology).
 * 4. Emits observational X-Bench-* headers (engine, fallback_reason) without altering queries.
 * 5. Renders the active mode's sidebar filters cleanly on the Storefront Shop page.
 */

defined( 'ABSPATH' ) || exit;

if ( '1' !== getenv( 'XFT77_BENCH_ENV' ) ) {
	return;
}

if ( ! defined( 'XFACETS_API_BASE' ) ) {
	define( 'XFACETS_API_BASE', 'https://bench-cp.wpxfacets.com/wp-json/xfacets/v1.0' );
}

add_filter(
	'http_request_host_is_external',
	static function ( $external, $host ) {
		$allowed = array(
			'bench-cp.wpxfacets.com',
			'bench-es.wpxfacets.com',
			'elasticsearch',
		);
		if ( in_array( strtolower( (string) $host ), $allowed, true ) ) {
			return true;
		}
		return $external;
	},
	10,
	2
);

add_filter(
	'http_request_args',
	static function ( $args, $url ) {
		$ca = '/etc/bench-tls/ca-bundle.pem';
		if ( is_readable( $ca ) && ( str_contains( (string) $url, 'bench-cp.wpxfacets.com' ) || str_contains( (string) $url, 'bench-es.wpxfacets.com' ) ) ) {
			$args['sslcertificates'] = $ca;
		}
		return $args;
	},
	99,
	2
);

add_action(
	'http_api_curl',
	static function ( $handle ) {
		$ca = '/etc/bench-tls/ca-bundle.pem';
		if ( is_readable( $ca ) ) {
			curl_setopt( $handle, CURLOPT_CAINFO, $ca );
		}
	},
	99,
	1
);

// Standardize 12 products/page across Storefront & all benchmark modes.
add_filter( 'loop_shop_per_page', static fn() => 12, 99 );
add_filter( 'storefront_products_per_page', static fn() => 12, 99 );

// Disclosed benchmark-harness adjustment within XFacets_REST_Traffic_Guard's documented clamps:
// - Rate limit clamp: max 600 requests / min 10s window (= 60 RPS single-IP budget for load runs).
// - Circuit breaker clamp: max 10 failures, min 5s cooldown, max 10.0s slow_seconds threshold so
//   slow local SQL runs at 10k/50k do not prematurely poison subsequent scenarios during warmup.
add_filter(
	'xfacets_search_products_rate_limit',
	static function ( $cfg ) {
		if ( is_array( $cfg ) ) {
			$cfg['limit']  = 600;
			$cfg['window'] = 10;
		}
		return $cfg;
	},
	99
);

add_filter(
	'xfacets_search_products_circuit_breaker',
	static function ( $cfg ) {
		if ( is_array( $cfg ) ) {
			$cfg['failures']     = 10;
			$cfg['cooldown']     = 5;
			$cfg['slow_seconds'] = 10.0;
		}
		return $cfg;
	},
	99
);

// Observational-only telemetry header so the benchmark runner verifies engine & fallback accurately.
$GLOBALS['xft77_last_search_meta'] = null;
add_action(
	'xfacets_after_product_search',
	static function ( $summary ) {
		if ( is_array( $summary ) ) {
			$GLOBALS['xft77_last_search_meta'] = $summary;
		}
	},
	10,
	1
);

add_filter(
	'rest_post_dispatch',
	static function ( $response ) {
		if ( $response instanceof WP_REST_Response && is_array( $GLOBALS['xft77_last_search_meta'] ?? null ) ) {
			$meta = $GLOBALS['xft77_last_search_meta'];
			$response->header( 'X-Bench-Count-Relation', (string) ( $meta['count_relation'] ?? 'unknown' ) );
			$response->header( 'X-Bench-Engine', (string) ( $meta['engine'] ?? 'unknown' ) );
			$response->header( 'X-Bench-Fallback', (string) ( $meta['fallback_reason'] ?? 'none' ) );
		}
		return $response;
	},
	99
);

add_action(
	'send_headers',
	static function () {
		if ( headers_sent() ) {
			return;
		}
		if ( is_array( $GLOBALS['xft77_last_search_meta'] ?? null ) ) {
			$meta = $GLOBALS['xft77_last_search_meta'];
			header( 'X-Bench-Count-Relation: ' . (string) ( $meta['count_relation'] ?? 'unknown' ) );
			header( 'X-Bench-Engine: ' . (string) ( $meta['engine'] ?? 'unknown' ) );
			header( 'X-Bench-Fallback: ' . (string) ( $meta['fallback_reason'] ?? 'none' ) );
		} elseif ( 'elasticpress' === get_option( 'xft77_bench_active_mode', '' ) ) {
			global $wp_query;
			$es_ok = ( $wp_query instanceof WP_Query && ! empty( $wp_query->elasticsearch_success ) );
			header( 'X-Bench-Count-Relation: ' . ( $GLOBALS['xft77_ep_relation'] ?? 'unknown' ) );
			header( 'X-Bench-Engine: ' . ( $es_ok ? 'elasticpress_es' : 'wordpress' ) );
			header( 'X-Bench-Fallback: ' . ( $es_ok ? 'none' : 'ep_es_unavailable' ) );
		}
	}
);

// Render WPXFacets & FacetWP outside loop wrappers so AJAX swaps preserve sidebar controls.
add_action(
	'storefront_before_content',
	static function () {
		$mode = (string) get_option( 'xft77_bench_active_mode', '' );
		if ( '' === $mode || is_admin() || 'elasticpress' === $mode ) {
			return;
		}
		echo '<aside id="bench-filters" class="widget-area bench-filters" data-bench-mode="' . esc_attr( $mode ) . '" style="max-width:1100px;margin:0 auto 1.5rem;padding:1rem;border:1px solid #e2e8f0;">';
		if ( in_array( $mode, array( 'xfacets-local', 'xfacets-managed' ), true ) && function_exists( 'xfacets_filter_form' ) ) {
			echo do_shortcode( '[xfacets_filter_form]' );
		} elseif ( 'facetwp' === $mode && function_exists( 'facetwp_display' ) ) {
			foreach ( array( 'search', 'product_cat', 'product_brand', 'color', 'size', 'price', 'stock' ) as $slug ) {
				echo '<div class="bench-fwp-facet" data-facet-slug="' . esc_attr( $slug ) . '">';
				echo facetwp_display( 'facet', $slug ); // phpcs:ignore WordPress.Security.EscapeOutput.OutputNotEscaped
				echo '</div>';
			}
			echo facetwp_display( 'pager' ); // phpcs:ignore WordPress.Security.EscapeOutput.OutputNotEscaped
		}
		echo '</aside>';
	},
	5
);

// Storefront owns sidebar-1. Observe the main ES response before EP flattens totals.
// Only untimed control requests get the query and aggregations (never connection details).
$ep_control = $_SERVER['HTTP_X_BENCH_EP_CONTROL'] ?? '';
if ( 'any' === $ep_control ) {
	// EP applies this hook to both taxonomy clauses and facet aggregations.
	// Current and draft settings remain untouched.
	add_filter( 'ep_facet_match_type', static fn() => 'any', 99 );
}
add_filter(
	'ep_es_query_results',
	static function ( $results, $response, $query, $args, $object ) use ( $ep_control ) {
		if ( $object instanceof WP_Query && $object->is_main_query() ) {
			$GLOBALS['xft77_ep_relation'] = $response['hits']['total']['relation'] ?? 'unknown';
			if ( in_array( $ep_control, array( 'all', 'any' ), true ) ) {
				$diagnostic = array(
					'match_type'   => \ElasticPress\Features::factory()->get_registered_feature( 'facets' )->get_match_type(),
					'es_query'     => $query,
					'aggregations' => $response['aggregations'] ?? array(),
				);
				add_action(
					'wp_footer',
					static function () use ( $diagnostic ) {
						echo '<script type="application/json" id="xft77-ep-control">' . wp_json_encode( $diagnostic, JSON_HEX_TAG ) . '</script>';
					}
				);
			}
		}
		return $results;
	},
	99,
	5
);

// Ensure ElasticPress integrates main WooCommerce shop/product queries when elasticpress mode is active.
add_action(
	'pre_get_posts',
	static function ( $query ) {
		if ( is_admin() || ! $query->is_main_query() ) {
			return;
		}
		if ( 'elasticpress' !== get_option( 'xft77_bench_active_mode', '' ) ) {
			return;
		}
		if ( function_exists( 'is_shop' ) && ( is_shop() || is_post_type_archive( 'product' ) || is_product_category() || is_search() ) ) {
			$query->set( 'ep_integrate', true );
			// S5 uses a parent _stock_status clause. This cannot correlate stock to a matching child.
			if ( ! empty( $_GET['stock_status'] ) && 'instock' === $_GET['stock_status'] ) { // phpcs:ignore WordPress.Security.NonceVerification.Recommended
				$mq   = (array) $query->get( 'meta_query' );
				$mq[] = array(
					'key'     => '_stock_status',
					'value'   => 'instock',
					'compare' => '=',
				);
				$query->set( 'meta_query', $mq );
			}
		}
	},
	20
);
