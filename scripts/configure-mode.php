<?php
/**
 * Configure one benchmark mode natively, build its index, measure full + incremental indexing,
 * and report DB/ES storage footprint as JSON.
 *
 * Usage:
 *   wp eval-file /srv/bench-scripts/configure-mode.php <mode> <out-json>
 * Modes: xfacets-local | xfacets-managed | facetwp | elasticpress
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit( 1 );
}

@ini_set( 'memory_limit', '1024M' );

global $wpdb;

$mode     = isset( $args[0] ) ? (string) $args[0] : '';
$out_json = isset( $args[1] ) ? (string) $args[1] : '/srv/bench-artifacts/indexing.json';

$valid_modes = array( 'xfacets-local', 'xfacets-managed', 'facetwp', 'elasticpress' );
if ( ! in_array( $mode, $valid_modes, true ) ) {
	WP_CLI::error( 'Unsupported mode: ' . $mode );
}

update_option( 'xft77_bench_active_mode', $mode, true );
// Ensure WooCommerce's "Coming Soon" storefront gate is disabled on every restored snapshot.
update_option( 'woocommerce_hide_out_of_stock_items', 'no' );
update_option( 'woocommerce_default_catalog_orderby', 'date' );
update_option( 'woocommerce_coming_soon', 'no', true );
update_option( 'woocommerce_store_pages_only', 'no', true );

$report = array(
	'mode'                    => $mode,
	'configured_at_utc'       => gmdate( 'c' ),
	'full_index_seconds'      => 0.0,
	'incremental_100_seconds' => 0.0,
	'cli_batch_size'          => 0,
	'indexed_documents'       => 0,
	'products_per_minute'     => 0.0,
	'mysql_index_bytes'       => 0,
	'es_index_bytes'          => 0,
	'notes'                   => array(),
);

/** Helper: refresh and query Elasticsearch store stats directly (read-only measurement). */
$measure_es_stats = static function ( string $pattern = '*' ): array {
	$pass = (string) getenv( 'BENCH_ES_PASSWORD' );

	// Force segment refresh first so freshly bulk-indexed docs are immediately reflected in _stats.
	$refresh_ch = curl_init( 'http://elasticsearch:9200/' . rawurlencode( $pattern ) . '/_refresh' );
	curl_setopt_array(
		$refresh_ch,
		array(
			CURLOPT_POST           => true,
			CURLOPT_RETURNTRANSFER => true,
			CURLOPT_USERPWD        => 'elastic:' . $pass,
			CURLOPT_TIMEOUT        => 30,
		)
	);
	curl_exec( $refresh_ch );
	curl_close( $refresh_ch );

	$url = 'http://elasticsearch:9200/' . rawurlencode( $pattern ) . '/_stats/store,docs';
	$ch   = curl_init( $url );
	curl_setopt_array(
		$ch,
		array(
			CURLOPT_RETURNTRANSFER => true,
			CURLOPT_USERPWD        => 'elastic:' . $pass,
			CURLOPT_TIMEOUT        => 15,
		)
	);
	$body = (string) curl_exec( $ch );
	$code = (int) curl_getinfo( $ch, CURLINFO_HTTP_CODE );
	curl_close( $ch );
	if ( 200 !== $code ) {
		return array( 'docs' => 0, 'bytes' => 0 );
	}
	$data = json_decode( $body, true );
	return array(
		'docs'  => (int) ( $data['_all']['primaries']['docs']['count'] ?? 0 ),
		'bytes' => (int) ( $data['_all']['primaries']['store']['size_in_bytes'] ?? 0 ),
	);
};

// Pick 100 deterministic existing parent product IDs for incremental reindex measurement.
$sample_100_ids = array_map(
	'intval',
	$wpdb->get_col( "SELECT ID FROM {$wpdb->posts} WHERE post_type = 'product' AND post_status = 'publish' ORDER BY ID ASC LIMIT 100" )
);
$total_parents = (int) $wpdb->get_var( "SELECT COUNT(*) FROM {$wpdb->posts} WHERE post_type = 'product' AND post_status = 'publish'" );

if ( in_array( $mode, array( 'xfacets-local', 'xfacets-managed' ), true ) ) {
	if ( ! class_exists( 'XFacets_Install' ) ) {
		WP_CLI::error( 'XFacets plugin is not active.' );
	}

	XFacets_Install::install();

	// Create clean single filter form with our exact 7 benchmark facets.
	$existing_forms = get_posts(
		array(
			'post_type'   => array( 'xfacets_filter_form', 'xfacets_facet' ),
			'post_status' => 'any',
			'numberposts' => -1,
			'fields'      => 'ids',
		)
	);
	foreach ( $existing_forms as $fid ) {
		wp_delete_post( (int) $fid, true );
	}

	$form = new \XFacets\Models\XFacets_Filter_Form();
	$form->set_name( 'Benchmark Filters' );
	$form->save();
	$form_id = $form->get_id();
	update_option( 'xfacets_default_filter_form_id', $form_id );
	update_option( 'xfacets_initial_form_setup', true );
	update_option( XFacets_Install::DEFAULT_FACETS_OPTION, defined( 'XFacets_VERSION' ) ? XFacets_VERSION : '0.2.1', false );

	$defs = array(
		array(
			'title'        => 'Search',
			'slug'         => 'search',
			'source'       => \XFacets\Enums\XFacets_Enum_Facet_Source::SEARCH_FIELDS,
			'source_value' => '',
			'display_type' => \XFacets\Enums\XFacets_Enum_Facet_Display_Type::SEARCH,
		),
		array(
			'title'        => 'Category',
			'slug'         => 'product_cat',
			'source'       => \XFacets\Enums\XFacets_Enum_Facet_Source::TAXONOMY,
			'source_value' => 'product_cat',
			'display_type' => \XFacets\Enums\XFacets_Enum_Facet_Display_Type::CHECKBOX,
		),
		array(
			'title'        => 'Brand',
			'slug'         => 'product_brand',
			'source'       => \XFacets\Enums\XFacets_Enum_Facet_Source::TAXONOMY,
			'source_value' => 'product_brand',
			'display_type' => \XFacets\Enums\XFacets_Enum_Facet_Display_Type::CHECKBOX,
		),
		array(
			'title'        => 'Color',
			'slug'         => 'color',
			'source'       => \XFacets\Enums\XFacets_Enum_Facet_Source::PRODUCT_ATTRIBUTE,
			'source_value' => 'pa_color',
			'display_type' => \XFacets\Enums\XFacets_Enum_Facet_Display_Type::CHECKBOX,
		),
		array(
			'title'        => 'Size',
			'slug'         => 'size',
			'source'       => \XFacets\Enums\XFacets_Enum_Facet_Source::PRODUCT_ATTRIBUTE,
			'source_value' => 'pa_size',
			'display_type' => \XFacets\Enums\XFacets_Enum_Facet_Display_Type::CHECKBOX,
		),
		array(
			'title'        => 'Price',
			'slug'         => 'price',
			'source'       => \XFacets\Enums\XFacets_Enum_Facet_Source::WOOCOMMERCE,
			'source_value' => \XFacets\Enums\XFacets_Enum_Facet_Source_Value::PRICE,
			'display_type' => \XFacets\Enums\XFacets_Enum_Facet_Display_Type::SLIDER,
		),
		array(
			'title'        => 'In stock',
			'slug'         => 'stock',
			'source'       => \XFacets\Enums\XFacets_Enum_Facet_Source::WOOCOMMERCE,
			'source_value' => \XFacets\Enums\XFacets_Enum_Facet_Source_Value::STOCK,
			'display_type' => \XFacets\Enums\XFacets_Enum_Facet_Display_Type::CHECKBOX,
		),
	);

	foreach ( $defs as $order => $def ) {
		$type  = xfacets_map_display_type_to_ui_facet_type( $def['display_type'] );
		$facet = xfacets_factory_create_facet( 0, $type, $def['display_type'] );
		$facet->set_title( $def['title'] );
		$facet->set_slug( $def['slug'] );
		$facet->set_form_id( $form_id );
		$facet->set_source( $def['source'] );
		$facet->set_source_value( $def['source_value'] );
		$facet->set_display_type( $def['display_type'] );
		$facet->set_type( $type );
		$facet->set_show_when( 'always' );
		$facet->set_order( $order );
		$facet->save();
	}

	$settings = XFacets_Admin_Settings::get_settings();
	$settings['general']['product'] = array(
		'is_enabled'       => true,
		'filter_mode'      => ( 'xfacets-managed' === $mode ) ? 'elastic-search' : 'wp-query',
		'match_variations' => true,
	);

	if ( 'xfacets-managed' === $mode ) {
		$settings['auth'] = array(
			'licence_key'    => 'bench-local-licence-key',
			'licence_secret' => 'bench-local-licence-secret',
		);
		update_option( 'xfacets_settings', $settings, false );

		// Claim slot 1 via local control-plane stub and persist protected assignment.
		$slot_client = new XFacets_Index_Slot_API_Client();
		$list        = $slot_client->list_slots();
		if ( is_wp_error( $list ) ) {
			WP_CLI::error( 'Failed listing benchmark slots: ' . $list->get_error_message() );
		}
		$claimed = $slot_client->claim( 1, (int) $list['revision'] );
		if ( is_wp_error( $claimed ) ) {
			WP_CLI::error( 'Failed claiming benchmark slot 1: ' . $claimed->get_error_message() );
		}
		delete_option( 'xfacets_index_slot_disconnect_intent' );
		update_option( \XFacets\Indexables\XFacets_Index_Slot_Assignment::OPTION_NAME, $claimed->to_array(), false );
		XFacets_Index_Slot_Datastore::reset_memo();

		// Prime subscription quota cache from cp-stub.
		XFacets_Control_Plane_Client::get_subscription_data( true );

		// Measure full index rebuild via native WP-CLI command using XFacets' default 300-product CLI batch size
		// (XFacets_Product_Transport_Selector still chunks gateway writes to GATEWAY_BATCH_SIZE = 50 per HTTP POST).
		$report['cli_batch_size'] = 300;
		$t0 = microtime( true );
		WP_CLI::runcommand( 'xfacets index rebuild --batch-size=300 --yes', array( 'exit_error' => true ) );
		$t1 = microtime( true );

		$report['full_index_seconds']  = round( $t1 - $t0, 3 );
		$report['products_per_minute'] = $report['full_index_seconds'] > 0
			? round( ( $total_parents / $report['full_index_seconds'] ) * 60.0, 1 )
			: 0.0;
		$report['notes'][] = 'CLI batch size 300 (native XFacets_Indexer_Controller::DEFAULT_BATCH_SIZE); gateway transport chunks writes at 50 products/request and indexes nested product variations.';

		// Measure incremental reindex of 100 unchanged products.
		$ti0     = microtime( true );
		$indexer = XFacets_Indexer_Controller::instance();
		$indexer->sync_incremental_items( $sample_100_ids );
		$ti1 = microtime( true );
		$report['incremental_100_seconds'] = round( $ti1 - $ti0, 3 );

		$es_stats                    = $measure_es_stats( 'xfs-9999-*' );
		$report['indexed_documents'] = $es_stats['docs'];
		$report['es_index_bytes']    = $es_stats['bytes'];
	} else {
		update_option( 'xfacets_settings', $settings, false );
		$report['indexed_documents'] = $total_parents;
		$report['notes'][]           = 'Local WP Query mode requires no separate search or facet index table.';
	}
} elseif ( 'facetwp' === $mode ) {
	if ( ! function_exists( 'FWP' ) ) {
		WP_CLI::error( 'FacetWP plugin is not active.' );
	}

	// Woo's price indexer writes min/max into value/display_value itself.
	// Slider delegates to number_range, which requires source_other to enable intersect.
	$price = array(
		'name'         => 'price',
		'label'        => 'Price',
		'type'         => 'slider',
		'source'       => 'woo/price',
		'source_other' => 'woo/price',
		'compare_type' => 'intersect',
		'prefix'       => '€',
		'suffix'       => '',
		'reset_text'   => 'Reset',
		'format'       => '0,0',
		'step'         => '1',
	);
	$fwp_settings = array(
		'facets'    => array(
			array( 'name' => 'search', 'label' => 'Search', 'type' => 'search', 'search_engine' => '', 'placeholder' => 'Search products...' ),
			array( 'name' => 'product_cat', 'label' => 'Category', 'type' => 'checkboxes', 'source' => 'tax/product_cat', 'operator' => 'or', 'orderby' => 'count', 'count' => '100', 'hierarchical' => 'no', 'show_expanded' => 'no', 'ghosts' => 'no', 'preserve_ghosts' => 'no', 'soft_limit' => '10' ),
			array( 'name' => 'product_brand', 'label' => 'Brand', 'type' => 'checkboxes', 'source' => 'tax/product_brand', 'operator' => 'or', 'orderby' => 'count', 'count' => '500', 'hierarchical' => 'no', 'show_expanded' => 'no', 'ghosts' => 'no', 'preserve_ghosts' => 'no', 'soft_limit' => '10' ),
			array( 'name' => 'color', 'label' => 'Color', 'type' => 'checkboxes', 'source' => 'tax/pa_color', 'operator' => 'or', 'orderby' => 'count', 'count' => '50', 'hierarchical' => 'no', 'show_expanded' => 'no', 'ghosts' => 'no', 'preserve_ghosts' => 'no', 'soft_limit' => '10' ),
			array( 'name' => 'size', 'label' => 'Size', 'type' => 'checkboxes', 'source' => 'tax/pa_size', 'operator' => 'or', 'orderby' => 'count', 'count' => '50', 'hierarchical' => 'no', 'show_expanded' => 'no', 'ghosts' => 'no', 'preserve_ghosts' => 'no', 'soft_limit' => '10' ),
			$price,
			array( 'name' => 'stock', 'label' => 'In stock', 'type' => 'checkboxes', 'source' => 'woo/stock_status', 'operator' => 'or', 'orderby' => 'count', 'count' => '10', 'hierarchical' => 'no', 'show_expanded' => 'no', 'ghosts' => 'no', 'preserve_ghosts' => 'no', 'soft_limit' => '5' ),
		),
		'templates' => array(),
		'settings'  => array(
			'prefix'               => 'fwp_',
			'thousands_separator'  => ',',
			'decimal_separator'    => '.',
			'load_jquery'          => 'no',
			'debug_mode'           => 'off',
			'wc_enable_variations' => 'yes',
			'wc_index_all'         => 'yes',
		),
	);
	update_option( 'facetwp_settings', wp_json_encode( $fwp_settings ), false );

	// Launch indexing in a fresh WP-CLI subprocess so FacetWP_Integration_WooCommerce boots
	// with wc_enable_variations = 'yes' and registers all variation indexing hooks natively.
	// Flush WP's in-memory object cache every 1,000 posts so 50k catalogs do not exhaust PHP
	// memory (native `wp facetwp index` / `FWP()->indexer->index()` has no periodic cache flush).
	$fwp_index_code = <<<'PHP'
ini_set('memory_limit', '2048M');
$indexer  = FWP()->indexer;
$facets   = FWP()->helper->get_facets();
$post_ids = $indexer->get_post_ids_to_index();
$indexer->manage_temp_table('create');
$indexer->load_value_modifiers($facets);
foreach ($post_ids as $i => $pid) {
    $indexer->index_post($pid, $facets);
    if (0 === (($i + 1) % 1000)) {
        if (function_exists('wp_cache_flush')) {
            wp_cache_flush();
        }
        if (function_exists('gc_collect_cycles')) {
            gc_collect_cycles();
        }
    }
}
update_option('facetwp_last_indexed', time(), 'no');
$indexer->manage_temp_table('replace');
$indexer->manage_temp_table('delete');
echo wp_json_encode([
    'peak_php_memory_bytes' => memory_get_peak_usage(true),
    'facetwp_wc_index_all' => FWP()->helper->get_setting('wc_index_all'),
    'facetwp_wc_enable_variations' => FWP()->helper->get_setting('wc_enable_variations'),
    'facetwp_price_slider' => FWP()->helper->get_facet_by_name('price'),
]);
PHP;
	$fwp_script = '/tmp/xft77-fwp-index.php';
	file_put_contents( $fwp_script, "<?php\n" . $fwp_index_code . "\n" );
	$t0 = microtime( true );
	$metrics = WP_CLI::runcommand( "eval-file {$fwp_script}", array( 'launch' => true, 'exit_error' => true, 'return' => true ) );
	$t1 = microtime( true );
	@unlink( $fwp_script );
	$report += json_decode( trim( $metrics ), true, 512, JSON_THROW_ON_ERROR );
	$report['notes'][] = 'Full index subprocess peak includes PHP allocator overhead. Object cache and cycles flushed every 1,000 posts. Price ranges intersect inclusively.';

	$report['full_index_seconds']  = round( $t1 - $t0, 3 );
	$report['products_per_minute'] = $report['full_index_seconds'] > 0
		? round( ( $total_parents / $report['full_index_seconds'] ) * 60.0, 1 )
		: 0.0;

	// Incremental update of 100 products in a fresh subprocess with variation hooks active.
	$ids_php = implode( ',', $sample_100_ids );
	$ti0     = microtime( true );
	WP_CLI::runcommand(
		'eval "ini_set(\'memory_limit\', \'1024M\'); foreach (array(' . $ids_php . ') as \$pid) { FWP()->indexer->index(\$pid); }"',
		array( 'launch' => true, 'exit_error' => true )
	);
	$ti1 = microtime( true );
	$report['incremental_100_seconds'] = round( $ti1 - $ti0, 3 );

	$fwp_table = $wpdb->prefix . 'facetwp_index';
	// Refresh InnoDB table statistics so information_schema.TABLES reflects actual post-index disk usage.
	$wpdb->query( "ANALYZE TABLE {$fwp_table}" );
	$row_cnt   = (int) $wpdb->get_var( "SELECT COUNT(*) FROM {$fwp_table}" );
	$tbl_bytes = (int) $wpdb->get_var(
		$wpdb->prepare(
			'SELECT COALESCE(data_length + index_length, 0) FROM information_schema.TABLES WHERE table_schema = %s AND table_name = %s',
			DB_NAME,
			$fwp_table
		)
	);
	$report['indexed_documents'] = $row_cnt;
	$report['mysql_index_bytes'] = $tbl_bytes;
	$report['notes'][]           = "facetwp_index contains {$row_cnt} index rows across {$total_parents} parent products (wc_enable_variations=yes).";
} elseif ( 'elasticpress' === $mode ) {
	if ( ! class_exists( '\\ElasticPress\\Indexables' ) ) {
		WP_CLI::error( 'ElasticPress plugin is not active.' );
	}

	update_option( 'ep_host', defined( 'EP_HOST' ) ? EP_HOST : 'http://elastic:' . getenv( 'BENCH_ES_PASSWORD' ) . '@elasticsearch:9200' );
	$ep_features = array(
		'search'            => array( 'active' => true ),
		'woocommerce'       => array( 'active' => true ),
		'facets'            => array( 'active' => true, 'match_type' => 'all' ),
		'autosuggest'       => array( 'active' => false ),
		'protected_content' => array( 'active' => false ),
	);
	// Saving current through the API also replaces the draft applied by --setup.
	$features = \ElasticPress\Features::factory();
	foreach ( $ep_features as $slug => $settings ) {
		if ( false === $features->update_feature( $slug, $settings ) ) {
			WP_CLI::error( "Cannot configure ElasticPress feature {$slug}" );
		}
	}

	// Storefront renders sidebar-1 once via storefront_get_sidebar at priority 10.
	$widget_facets = array(
		2 => array( 'title' => 'Category', 'facet' => 'product_cat', 'orderby' => 'count', 'order' => 'desc', 'displayCount' => true ),
		3 => array( 'title' => 'Brand', 'facet' => 'product_brand', 'orderby' => 'count', 'order' => 'desc', 'displayCount' => true ),
		4 => array( 'title' => 'Color', 'facet' => 'pa_color', 'orderby' => 'count', 'order' => 'desc', 'displayCount' => true ),
		5 => array( 'title' => 'Size', 'facet' => 'pa_size', 'orderby' => 'count', 'order' => 'desc', 'displayCount' => true ),
		'_multiwidget' => 1,
	);
	update_option( 'widget_ep-facet', $widget_facets );
	$sidebars              = get_option( 'sidebars_widgets', array() );
	$sidebars['sidebar-1'] = array( 'ep-facet-2', 'ep-facet-3', 'ep-facet-4', 'ep-facet-5' );
	update_option( 'sidebars_widgets', $sidebars );

	$report['cli_batch_size'] = 300;
	$t0 = microtime( true );
	WP_CLI::runcommand( 'elasticpress sync --setup --yes --per-page=300', array( 'exit_error' => true ) );
	$t1 = microtime( true );

	$report['full_index_seconds']  = round( $t1 - $t0, 3 );
	$report['products_per_minute'] = $report['full_index_seconds'] > 0
		? round( ( $total_parents / $report['full_index_seconds'] ) * 60.0, 1 )
		: 0.0;
	$report['notes'][] = 'CLI per-page aligned to 300 (native ElasticPress default is 350); indexes parent posts only (no WooCommerce variation documents).';

	// Incremental update of 100 products.
	$ti0 = microtime( true );
	$ids_csv = implode( ',', $sample_100_ids );
	WP_CLI::runcommand( "elasticpress sync --include={$ids_csv} --yes", array( 'exit_error' => true ) );
	$ti1 = microtime( true );
	$report['incremental_100_seconds'] = round( $ti1 - $ti0, 3 );

	$es_stats                    = $measure_es_stats( '*post*' );
	$report['indexed_documents'] = $es_stats['docs'];
	$report['es_index_bytes']    = $es_stats['bytes'];
}

$out_dir = dirname( $out_json );
if ( ! is_dir( $out_dir ) ) {
	mkdir( $out_dir, 0775, true );
}
file_put_contents( $out_json, json_encode( $report, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES ) . "\n" );
WP_CLI::success( sprintf( 'Mode %s configured & indexed: full=%.3fs, inc100=%.3fs, docs=%d', $mode, $report['full_index_seconds'], $report['incremental_100_seconds'], $report['indexed_documents'] ) );
