<?php
// Run via wp eval-file in a fresh process after all sync commands have exited.
// Export selected fields only. Whole option records may contain credentials.
$settings = array(
	'woocommerce_hide_out_of_stock_items' => get_option( 'woocommerce_hide_out_of_stock_items' ),
	'woocommerce_default_catalog_orderby' => get_option( 'woocommerce_default_catalog_orderby' ),
	'xfacets_match_variations'             => null,
	'elasticpress_match_type'              => null,
	'facetwp_wc_index_all'                 => null,
);
if ( class_exists( 'XFacets_Admin_Settings' ) ) {
	$settings['xfacets_match_variations'] = XFacets_Admin_Settings::get_settings()['general']['product']['match_variations'] ?? null;
	$settings['rest_rate_limit']          = apply_filters( 'xfacets_search_products_rate_limit', array() );
	$settings['rest_circuit_breaker']     = apply_filters( 'xfacets_search_products_circuit_breaker', array() );
}
if ( function_exists( 'FWP' ) ) {
	$helper = FWP()->helper;
	$settings['facetwp_wc_index_all']         = $helper->get_setting( 'wc_index_all', 'no' );
	$settings['facetwp_wc_enable_variations'] = $helper->get_setting( 'wc_enable_variations', 'no' );
	$settings['facetwp_price_slider']         = $helper->get_facet_by_name( 'price' );
}
if ( class_exists( '\ElasticPress\Features' ) ) {
	$features = \ElasticPress\Features::factory();
	$settings['elasticpress_match_type'] = $features->get_registered_feature( 'facets' )->get_match_type();
	$settings['elasticpress_active_features'] = array_keys(
		array_filter( $features->registered_features, static fn( $feature ) => $feature->is_active() )
	);
}
echo wp_json_encode( $settings );
