<?php
/**
 * Run after storefront measurements only. Change 100 synthetic simple products
 * via WooCommerce, then explicitly reindex. Keep write and index time separate.
 */
if ( '1' !== getenv( 'XFT77_BENCH_ENV' ) || ! defined( 'WP_CLI' ) ) {
	exit( 1 );
}

$mode = get_option( 'xft77_bench_active_mode' );
$path = $args[0];
$report = json_decode( file_get_contents( $path ), true, 512, JSON_THROW_ON_ERROR );
if ( $report['mode'] !== $mode ) {
	WP_CLI::error( 'Indexing report and active mode differ.' );
}

$products = wc_get_products( array(
	'type'    => 'simple',
	'status'  => 'publish',
	'limit'   => 100,
	'orderby' => 'ID',
	'order'   => 'ASC',
) );
if ( 100 !== count( $products ) ) {
	WP_CLI::error( 'Expected 100 simple products.' );
}
$original = array();
foreach ( $products as $product ) {
	$original[ $product->get_id() ] = array( $product->get_regular_price(), $product->get_stock_status() );
}

$save = static function ( int $round ) use ( $products, $original ) {
	foreach ( $products as $product ) {
		list( $price, $stock ) = $original[ $product->get_id() ];
		$product->set_regular_price( (float) $price + $round );
		$product->set_stock_status( $round % 2 ? ( 'instock' === $stock ? 'outofstock' : 'instock' ) : $stock );
		$product->save();
	}
};

$reindex = static function () use ( $mode, $original ) {
	$ids = array_keys( $original );
	if ( 'xfacets-managed' === $mode ) {
		$result = XFacets_Indexer_Controller::instance()->sync_incremental_items( $ids );
		if ( count( $ids ) !== $result->succeeded ) {
			throw new RuntimeException( 'Incomplete Managed batch.' );
		}
	} elseif ( 'facetwp' === $mode ) {
		foreach ( $ids as $id ) {
			FWP()->indexer->index( $id );
		}
	} elseif ( 'elasticpress' === $mode ) {
		$command = 'elasticpress sync --include=' . implode( ',', $ids ) . ' --yes';
		$result  = WP_CLI::runcommand( $command, array( 'launch' => true, 'return' => 'all', 'exit_error' => false ) );
		if ( 0 !== $result->return_code ) {
			throw new RuntimeException( 'ElasticPress batch sync failed.' );
		}
	}
};

$report['notes'][] = 'After storefront timing, three rounds on the same 100 simple products add EUR 1 and toggle stock each round. Saves include plugin hooks. Explicit reindex includes CLI launch for ElasticPress. Original price and stock restored.';
$report['changed_product_ids'] = array_keys( $original );
try {
	for ( $round = 1; $round <= 3; ++$round ) {
		$start = microtime( true );
		$save( $round );
		$saved = microtime( true );
		$reindex();
		$report['changed_100_samples'][] = array(
			'save_seconds'    => round( $saved - $start, 3 ),
			'reindex_seconds' => 'xfacets-local' === $mode ? null : round( microtime( true ) - $saved, 3 ),
		);
	}
} finally {
	$save( 0 );
	$reindex();
}
if ( false === file_put_contents( $path, wp_json_encode( $report, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES ) . "\n" ) ) {
	WP_CLI::error( 'Cannot save update timings.' );
}
