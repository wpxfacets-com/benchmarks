<?php
/**
 * Run the unmodified generator in this scope and retain IDs from its in-memory
 * catalog. Never derive expected membership from a plugin's index or response.
 */
require '/srv/bench-generator/generate_catalog.php';

$ground_truth['schema_version'] = 2;
$ground_truth['variation_trap_ids'] = array();
foreach ( $products_summary as $product ) {
	// The generator seeds the first $trap_built variable parents, in creation order.
	if ( 'variable' === $product['type'] && count( $ground_truth['variation_trap_ids'] ) < $trap_built ) {
		$ground_truth['variation_trap_ids'][] = $product['id'];
	}
}
foreach ( $scenarios_cfg['scenarios'] as $scenario ) {
	$id     = $scenario['id'];
	$needle = trim( $scenario['search'] ?? '' );
	$ids    = array();
	foreach ( $products_summary as $product ) {
		if ( '' !== $needle && false === stripos( $product['title'], $needle ) ) {
			continue;
		}
		if ( $matches_filters( $product, $scenario['filters'], true ) ) {
			$ids[] = $product['id'];
		}
	}
	$expected = $ground_truth['scenarios'][ $id ];
	if ( count( $ids ) !== $expected['total_strict_variation'] || array_diff( $expected['page_ids_strict'], $ids ) ) {
		WP_CLI::error( "Inconsistent ground truth for {$id}" );
	}
	// The generator creates parents in strictly increasing date and ID order.
	$ground_truth['scenarios'][ $id ]['strict_ids'] = array_reverse( $ids );
	if ( 'price' === ( $scenario['orderby'] ?? '' ) ) {
		$id_set      = array_flip( $ids );
		$price_by_id = array();
		foreach ( $products_summary as $product ) {
			if ( isset( $id_set[ $product['id'] ] ) ) {
				$price_by_id[ (string) $product['id'] ] = round( (float) $product['min_price'], 2 );
			}
		}
		$ground_truth['scenarios'][ $id ]['price_by_id']          = $price_by_id;
		$ground_truth['scenarios'][ $id ]['expected_page_prices'] = array_map(
			static fn( $pid ) => $price_by_id[ (string) $pid ] ?? null,
			$expected['page_ids_strict']
		);
	}
}
if ( false === file_put_contents( $gt_out_path, wp_json_encode( $ground_truth, JSON_PRETTY_PRINT ) . "\n" ) ) {
	WP_CLI::error( "Cannot save complete ground truth to {$gt_out_path}" );
}
