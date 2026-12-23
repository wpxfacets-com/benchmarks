<?php
/**
 * Deterministic seeded WooCommerce catalog generator for XFT-77 benchmarks.
 *
 * Usage inside WordPress container:
 *   wp eval-file /srv/bench-generator/generate_catalog.php 1k /srv/bench-artifacts/ground-truth-1k.json
 *
 * Produces repeatable simple & variable products (with mixed variation-level stock),
 * hierarchical categories, medium/high-cardinality brands, attributes (pa_color, pa_size,
 * pa_material), WooCommerce lookup tables (wc_product_meta_lookup & wc_product_attributes_lookup),
 * and mathematical ground truth for the correctness gate.
 */

if ( ! defined( 'ABSPATH' ) ) {
	fwrite( STDERR, "Run via WP-CLI: wp eval-file generate_catalog.php <profile> <ground-truth-out>\n" );
	exit( 1 );
}

@ini_set( 'memory_limit', '1024M' );

global $wpdb;

$profile_name = isset( $args[0] ) ? (string) $args[0] : '1k';
$gt_out_path  = isset( $args[1] ) ? (string) $args[1] : "/srv/bench-artifacts/ground-truth-{$profile_name}.json";

$config_path = '/srv/bench-config/catalog-profiles.json';
if ( ! is_readable( $config_path ) ) {
	WP_CLI::error( "Cannot read $config_path" );
}
$config = json_decode( (string) file_get_contents( $config_path ), true );
if ( ! is_array( $config ) || empty( $config['profiles'][ $profile_name ] ) ) {
	WP_CLI::error( "Unknown catalog profile: $profile_name" );
}

$profile = $config['profiles'][ $profile_name ];
$seed    = (int) ( $config['seed'] ?? 20261223 );

/**
 * Self-contained deterministic SplitMix32 PRNG (independent of PHP platform mt_rand changes).
 */
final class BenchRng {
	private int $state;

	public function __construct( int $seed ) {
		$this->state = $seed & 0x7fffffff;
	}

	public function next_int( int $min, int $max ): int {
		if ( $min >= $max ) {
			return $min;
		}
		// Linear congruential + xorshift mix, strictly 31-bit safe.
		$this->state = ( ( $this->state * 1103515245 ) + 12345 ) & 0x7fffffff;
		$x           = $this->state;
		$x          ^= ( $x >> 13 );
		$x           = ( $x * 1664525 + 1013904223 ) & 0x7fffffff;
		$span        = $max - $min + 1;
		return $min + ( $x % $span );
	}

	public function next_float(): float {
		return $this->next_int( 0, 999999 ) / 1000000.0;
	}

	/** @template T @param array<int, T> $items @return T */
	public function pick( array $items ) {
		return $items[ $this->next_int( 0, count( $items ) - 1 ) ];
	}

	/** @template T @param array<int, T> $items @return array<int, T> */
	public function sample( array $items, int $count ): array {
		$pool = array_values( $items );
		$n    = count( $pool );
		$k    = min( $count, $n );
		for ( $i = 0; $i < $k; $i++ ) {
			$j          = $this->next_int( $i, $n - 1 );
			$tmp        = $pool[ $i ];
			$pool[ $i ] = $pool[ $j ];
			$pool[ $j ] = $tmp;
		}
		return array_slice( $pool, 0, $k );
	}
}

$rng        = new BenchRng( $seed );
$start_time = microtime( true );

WP_CLI::log( "Generating deterministic catalog profile '{$profile_name}' (seed={$seed}, parents={$profile['parent_products']})..." );

// 1. Ensure WooCommerce attributes exist (pa_color, pa_size, pa_material) and product_brand taxonomy exists.
$attr_defs = array(
	'color'    => 'Color',
	'size'     => 'Size',
	'material' => 'Material',
);
foreach ( $attr_defs as $slug => $label ) {
	if ( ! wc_attribute_taxonomy_id_by_name( $slug ) ) {
		$res = wc_create_attribute(
			array(
				'name'         => $label,
				'slug'         => $slug,
				'type'         => 'select',
				'order_by'     => 'menu_order',
				'has_archives' => false,
			)
		);
		if ( is_wp_error( $res ) ) {
			WP_CLI::error( "Failed creating attribute {$slug}: " . $res->get_error_message() );
		}
	}
	$tax = 'pa_' . $slug;
	if ( ! taxonomy_exists( $tax ) ) {
		register_taxonomy( $tax, array( 'product' ), array( 'hierarchical' => false, 'public' => true ) );
	}
}
delete_transient( 'wc_attribute_taxonomies' );

if ( ! taxonomy_exists( 'product_brand' ) ) {
	register_taxonomy( 'product_brand', array( 'product' ), array( 'hierarchical' => true, 'public' => true ) );
}

// 2. Purge any previous benchmark products/variations and lookup rows cleanly.
WP_CLI::log( 'Cleaning existing products and lookup tables...' );
$existing_ids = $wpdb->get_col( "SELECT ID FROM {$wpdb->posts} WHERE post_type IN ('product', 'product_variation')" );
if ( ! empty( $existing_ids ) ) {
	foreach ( array_chunk( array_map( 'intval', $existing_ids ), 1000 ) as $chunk ) {
		$in = implode( ',', $chunk );
		$wpdb->query( "DELETE FROM {$wpdb->postmeta} WHERE post_id IN ($in)" );
		$wpdb->query( "DELETE FROM {$wpdb->term_relationships} WHERE object_id IN ($in)" );
		$wpdb->query( "DELETE FROM {$wpdb->posts} WHERE ID IN ($in)" );
	}
}
$wpdb->query( "TRUNCATE TABLE {$wpdb->prefix}wc_product_meta_lookup" );
$wpdb->query( "TRUNCATE TABLE {$wpdb->prefix}wc_product_attributes_lookup" );

// Helper to ensure term exists and return [term_id, term_taxonomy_id].
$ensure_term = static function ( string $taxonomy, string $name, string $slug, int $parent_term_id = 0 ) use ( $wpdb ): array {
	$existing = get_term_by( 'slug', $slug, $taxonomy );
	if ( $existing && ! is_wp_error( $existing ) ) {
		return array(
			'term_id' => (int) $existing->term_id,
			'tt_id'   => (int) $existing->term_taxonomy_id,
			'slug'    => $slug,
			'name'    => $name,
		);
	}
	$inserted = wp_insert_term( $name, $taxonomy, array( 'slug' => $slug, 'parent' => $parent_term_id ) );
	if ( is_wp_error( $inserted ) ) {
		$existing = get_term_by( 'slug', $slug, $taxonomy );
		if ( ! $existing ) {
			WP_CLI::error( "Failed inserting term {$taxonomy}:{$slug} — " . $inserted->get_error_message() );
		}
		return array(
			'term_id' => (int) $existing->term_id,
			'tt_id'   => (int) $existing->term_taxonomy_id,
			'slug'    => $slug,
			'name'    => $name,
		);
	}
	return array(
		'term_id' => (int) $inserted['term_id'],
		'tt_id'   => (int) $inserted['term_taxonomy_id'],
		'slug'    => $slug,
		'name'    => $name,
	);
};

// Ensure WooCommerce product_type & product_visibility terms.
$pt_simple   = $ensure_term( 'product_type', 'simple', 'simple' );
$pt_variable = $ensure_term( 'product_type', 'variable', 'variable' );
$vis_oos     = $ensure_term( 'product_visibility', 'outofstock', 'outofstock' );

// 3. Create deterministic categories (always anchored with footwear & outerwear first).
$parent_cat_specs = array(
	array( 'Footwear', 'footwear', array( 'Hiking Boots', 'Running Shoes', 'Trail Shoes', 'Winter Boots', 'Mountaineering Boots', 'Approach Shoes', 'Sandals', 'Climbing Shoes' ) ),
	array( 'Outerwear', 'outerwear', array( 'Winter Jackets', 'Hardshell Jackets', 'Down Parkas', 'Fleece Midlayers', 'Softshell Jackets', 'Rain Coats', 'Windbreakers', 'Ski Jackets' ) ),
	array( 'Backpacks', 'backpacks', array( 'Daypacks', 'Trekking Packs', 'Alpine Packs', 'Hydration Vests', 'Duffel Bags', 'Dry Bags', 'Laptop Packs', 'Travel Packs' ) ),
	array( 'Camping', 'camping', array( 'Tents', 'Sleeping Bags', 'Sleeping Pads', 'Camp Stoves', 'Headlamps', 'Trekking Poles', 'Bivy Sacks', 'Lanterns' ) ),
	array( 'Pants & Shorts', 'pants-shorts', array( 'Hiking Pants', 'Trekking Shorts', 'Rain Pants', 'Ski Pants', 'Softshell Pants', 'Climbing Pants', 'Thermal Tights', 'Convertible Pants' ) ),
	array( 'Base Layers', 'base-layers', array( 'Merino Tops', 'Merino Bottoms', 'Synthetic Tops', 'Compression Layers', 'Thermal Shirts', 'Socks', 'Neck Gaiters', 'Liners' ) ),
	array( 'Climbing Gear', 'climbing-gear', array( 'Harnesses', 'Carabiners', 'Ropes', 'Helmets', 'Quickdraws', 'Chalk Bags', 'Belay Devices', 'Crampons' ) ),
	array( 'Accessories', 'accessories', array( 'Gloves', 'Beanies', 'Sunglasses', 'Gaiters', 'Water Bottles', 'Insulated Flasks', 'First Aid Kits', 'GPS Watches' ) ),
	array( 'Cycling', 'cycling', array( 'Bike Helmets', 'Cycling Jerseys', 'Bib Shorts', 'Bike Bags', 'Bike Lights', 'Cycling Shoes', 'Gloves Cycling', 'Pumps' ) ),
	array( 'Winter Sports', 'winter-sports', array( 'Touring Skis', 'Ski Boots', 'Snowshoes', 'Avalanche Beacons', 'Ski Goggles', 'Ski Poles', 'Shovels', 'Probes' ) ),
	array( 'Water Sports', 'water-sports', array( 'Wetsuits', 'Life Vests', 'Paddles', 'Drysuits', 'Water Shoes', 'Kayak Bags', 'Tow Lines', 'Rash Guards' ) ),
	array( 'Electronics', 'electronics', array( 'Solar Chargers', 'Power Banks', 'Action Cams', 'Altimeters', 'Satellite Messengers', 'Headlamp Batteries', 'Radio Sets', 'Sensor Straps' ) ),
);

$cat_parents  = array();
$cat_children = array(); // parent_slug => list of child terms
$max_p_cats   = min( (int) $profile['categories_parent'], count( $parent_cat_specs ) );
$max_c_cats   = (int) $profile['categories_child_per_parent'];

for ( $i = 0; $i < $max_p_cats; $i++ ) {
	list( $pname, $pslug, $cnames ) = $parent_cat_specs[ $i ];
	$pterm                          = $ensure_term( 'product_cat', $pname, $pslug, 0 );
	$cat_parents[ $pslug ]          = $pterm;
	$cat_children[ $pslug ]         = array();
	for ( $j = 0; $j < min( $max_c_cats, count( $cnames ) ); $j++ ) {
		$cname                    = $cnames[ $j ];
		$cslug                    = sanitize_title( $cname );
		$cat_children[ $pslug ][] = $ensure_term( 'product_cat', $cname, $cslug, $pterm['term_id'] );
	}
}
$cat_parent_slugs = array_keys( $cat_parents );

// 4. Create deterministic brands (always anchored with alpine-pro, nordic-peak, bergwerk first).
$anchor_brands = array(
	array( 'Alpine Pro', 'alpine-pro' ),
	array( 'Nordic Peak', 'nordic-peak' ),
	array( 'Bergwerk', 'bergwerk' ),
	array( 'Gipfelkraft', 'gipfelkraft' ),
	array( 'Felswand', 'felswand' ),
	array( 'Kaltluft', 'kaltluft' ),
	array( 'Talgrund', 'talgrund' ),
	array( 'Hochland', 'hochland' ),
);
$brands      = array();
$brand_count = (int) $profile['brands'];
for ( $i = 0; $i < $brand_count; $i++ ) {
	if ( $i < count( $anchor_brands ) ) {
		list( $bname, $bslug ) = $anchor_brands[ $i ];
	} else {
		$bname = sprintf( 'Outdoor Brand %03d', $i + 1 );
		$bslug = sprintf( 'outdoor-brand-%03d', $i + 1 );
	}
	$brands[] = $ensure_term( 'product_brand', $bname, $bslug );
}

// 5. Create deterministic attributes (pa_color, pa_size, pa_material).
$color_pool = array(
	'black', 'navy', 'olive', 'graphite', 'slate', 'rust', 'ochre', 'forest',
	'cobalt', 'burgundy', 'sand', 'stone', 'charcoal', 'teal', 'amber', 'crimson',
	'moss', 'indigo', 'ivory', 'copper',
);
$size_pool = array( 'xs', 's', 'm', 'l', 'xl', 'xxl', '38', '40', '42', '44', '46', '48' );
$mat_pool  = array(
	'gore-tex', 'merino-wool', 'ripstop-nylon', 'nubuck-leather', 'recycled-polyester',
	'softshell-stretch', 'cordura', 'goose-down', 'primaloft', 'carbon-fiber',
	'titanium', 'vibram-rubber', 'canvas', 'hemp-blend', 'fleece-300', 'dyneema',
	'full-grain-leather', 'mesh-breathable', 'neoprene', 'kevlar-reinforced',
);

$colors = array();
foreach ( array_slice( $color_pool, 0, (int) $profile['colors'] ) as $c ) {
	$colors[] = $ensure_term( 'pa_color', ucfirst( $c ), $c );
}
$sizes = array();
foreach ( array_slice( $size_pool, 0, (int) $profile['sizes'] ) as $s ) {
	$sizes[] = $ensure_term( 'pa_size', strtoupper( $s ), $s );
}
$materials = array();
foreach ( array_slice( $mat_pool, 0, (int) $profile['materials'] ) as $m ) {
	$materials[] = $ensure_term( 'pa_material', ucwords( str_replace( '-', ' ', $m ) ), $m );
}

// Lookup maps for quick access.
$color_by_slug = array();
foreach ( $colors as $t ) {
	$color_by_slug[ $t['slug'] ] = $t;
}
$size_by_slug = array();
foreach ( $sizes as $t ) {
	$size_by_slug[ $t['slug'] ] = $t;
}

// Title vocabularies (English + DACH German compound nouns).
$en_adjectives = array( 'Waterproof', 'Insulated', 'Ultralight', 'Breathable', 'Alpine', 'All-Weather', 'Pro', 'Trail', 'Expedition', 'Thermal' );
$en_nouns      = array(
	'footwear'      => array( 'Hiking Boot', 'Trail Running Shoe', 'Approach Shoe', 'Mountain Boot' ),
	'outerwear'     => array( 'Hardshell Jacket', 'Winter Parka', 'Down Jacket', 'Softshell Jacket' ),
	'backpacks'     => array( 'Trekking Pack', 'Alpine Daypack', 'Expedition Rucksack', 'Hydration Vest' ),
	'camping'       => array( 'Ultralight Tent', 'Sleeping Bag', 'Trekking Pole Set', 'Camp Stove' ),
	'pants-shorts'  => array( 'Trekking Pants', 'Hardshell Overpants', 'Alpine Shorts', 'Softshell Trousers' ),
	'base-layers'   => array( 'Merino Base Layer', 'Thermal Longsleeve', 'Expedition Socks', 'Zip Neck Top' ),
	'climbing-gear' => array( 'Climbing Harness', 'Alpine Helmet', 'Carabiner Set', 'Dynamic Rope' ),
	'accessories'   => array( 'Alpine Gloves', 'Merino Beanie', 'Insulated Flask', 'Glacier Sunglasses' ),
	'default'       => array( 'Outdoor Equipment', 'Performance Gear', 'Mountain Kit', 'Touring System' ),
);
$de_nouns = array(
	'footwear'  => array( 'Wanderschuhe', 'Herren-Wanderschuhe', 'Damen-Laufschuhe', 'Bergschuhe', 'Fussballschuhe', 'Trekkingschuhe' ),
	'outerwear' => array( 'Winterjacke', 'Regenjacke', 'Funktionsjacke', 'Daunenjacke', 'Hardshelljacke' ),
	'default'   => array( 'Wanderrucksack', 'Trekkinghose', 'Bergausruestung', 'Outdoor-Handschuhe', 'Funktionsunterwaesche' ),
);

// Ground-truth accumulators.
$total_parents   = (int) $profile['parent_products'];
$var_ratio       = (float) $profile['variable_ratio'];
$var_min         = (int) $profile['variations_min'];
$var_max         = (int) $profile['variations_max'];
$dach_ratio      = (float) $profile['dach_compound_ratio'];
$price_min_cfg   = (int) $profile['price_min'];
$price_max_cfg   = (int) $profile['price_max'];
$oos_simple_rate = (float) $profile['out_of_stock_simple_ratio'];
$oos_var_rate    = (float) $profile['out_of_stock_variation_ratio'];

$base_ts = strtotime( '2026-01-01 00:00:00 UTC' );

// Load scenario definitions to compute exact mathematical ground truth in one pass.
$scenarios_cfg = json_decode( (string) file_get_contents( '/srv/bench-config/scenarios.json' ), true );

// Track every generated parent product summary for exact ground-truth computation.
$products_summary = array();

// Batch buffers.
$post_meta_rows  = array();
$term_rel_rows   = array();
$meta_lookup     = array();
$attr_lookup     = array();
$simple_count    = 0;
$variable_count  = 0;
$variation_total = 0;

$flush_batches = static function () use ( $wpdb, &$post_meta_rows, &$term_rel_rows, &$meta_lookup, &$attr_lookup ): void {
	if ( ! empty( $post_meta_rows ) ) {
		foreach ( array_chunk( $post_meta_rows, 500 ) as $chunk ) {
			$wpdb->query( "INSERT INTO {$wpdb->postmeta} (post_id, meta_key, meta_value) VALUES " . implode( ',', $chunk ) );
		}
		$post_meta_rows = array();
	}
	if ( ! empty( $term_rel_rows ) ) {
		foreach ( array_chunk( $term_rel_rows, 500 ) as $chunk ) {
			$wpdb->query( "INSERT IGNORE INTO {$wpdb->term_relationships} (object_id, term_taxonomy_id, term_order) VALUES " . implode( ',', $chunk ) );
		}
		$term_rel_rows = array();
	}
	if ( ! empty( $meta_lookup ) ) {
		foreach ( array_chunk( $meta_lookup, 500 ) as $chunk ) {
			$wpdb->query(
				"INSERT INTO {$wpdb->prefix}wc_product_meta_lookup
				(product_id, sku, virtual, downloadable, min_price, max_price, onsale, stock_quantity, stock_status, rating_count, average_rating, total_sales, tax_status, tax_class)
				VALUES " . implode( ',', $chunk )
			);
		}
		$meta_lookup = array();
	}
	if ( ! empty( $attr_lookup ) ) {
		foreach ( array_chunk( $attr_lookup, 500 ) as $chunk ) {
			$wpdb->query(
				"INSERT IGNORE INTO {$wpdb->prefix}wc_product_attributes_lookup
				(product_id, product_or_parent_id, taxonomy, term_id, is_variation_attribute, in_stock)
				VALUES " . implode( ',', $chunk )
			);
		}
		$attr_lookup = array();
	}
};

$esc = static fn( string $v ): string => "'" . esc_sql( $v ) . "'";

// Reserve deterministic sequential post IDs cleanly by inserting parent posts in batches and capturing IDs.
// We insert in chunks of 250 parent products (with their variations) so memory stays low even at 50k.
$batch_size = 250;

$wpdb->query( 'SET autocommit = 0' );
$wpdb->query( 'SET unique_checks = 0' );

// Deterministic variation-stock trap counter (guarantees at least 20 variable products with
// parent having BOTH black & m via different variations, where black+m itself is out-of-stock).
$trap_target = max( 20, (int) floor( $total_parents * 0.015 ) );
$trap_built  = 0;

for ( $idx = 1; $idx <= $total_parents; $idx++ ) {
	// Weight first two categories slightly higher so footwear & outerwear always have solid density,
	// while distributing across all categories cleanly.
	if ( $rng->next_float() < 0.28 ) {
		$pcat_slug = ( $rng->next_int( 0, 1 ) === 0 ) ? 'footwear' : 'outerwear';
	} else {
		$pcat_slug = $rng->pick( $cat_parent_slugs );
	}
	$pcat_term = $cat_parents[ $pcat_slug ];
	$ccat_term = ! empty( $cat_children[ $pcat_slug ] ) ? $rng->pick( $cat_children[ $pcat_slug ] ) : null;

	// Power-law-like brand distribution: top 8 anchor brands get ~30% of products, rest spread across all brands.
	if ( $rng->next_float() < 0.30 ) {
		$brand_term = $brands[ $rng->next_int( 0, min( 7, count( $brands ) - 1 ) ) ];
	} else {
		$brand_term = $rng->pick( $brands );
	}
	$mat_term = $rng->pick( $materials );

	$is_dach  = ( $rng->next_float() < $dach_ratio );
	$is_var   = ( $rng->next_float() < $var_ratio ) || ( $trap_built < $trap_target && $idx <= $trap_target * 3 );
	$adj      = $rng->pick( $en_adjectives );
	if ( $is_dach ) {
		$noun_list = $de_nouns[ $pcat_slug ] ?? $de_nouns['default'];
		$noun      = $rng->pick( $noun_list );
		$title     = sprintf( '%s %s %s-%05d', $brand_term['name'], $noun, $adj, $idx );
	} else {
		$noun_list = $en_nouns[ $pcat_slug ] ?? $en_nouns['default'];
		$noun      = $rng->pick( $noun_list );
		$title     = sprintf( '%s %s %s %05d', $brand_term['name'], $adj, $noun, $idx );
	}

	$sku         = sprintf( 'XFB-%06d', $idx );
	$ean         = sprintf( '401234%07d', $idx );
	$slug        = sprintf( 'bench-product-%06d', $idx );
	$post_date   = gmdate( 'Y-m-d H:i:s', $base_ts + ( $idx * 60 ) );
	$excerpt     = sprintf( '%s %s crafted with %s. Article %s / EAN %s.', $brand_term['name'], $noun, $mat_term['name'], $sku, $ean );
	$content     = $excerpt . ' Engineered for demanding alpine and daily outdoor conditions across DACH retail catalogs.';
	// Realistic retail price distribution: 65% mid-range (40-450), 35% full range.
	if ( $rng->next_float() < 0.65 ) {
		$base_price = $rng->next_int( max( $price_min_cfg, 40 ), min( $price_max_cfg, 450 ) );
	} else {
		$base_price = $rng->next_int( $price_min_cfg, $price_max_cfg );
	}
	$rating_cnt  = $rng->next_int( 0, 85 );
	$avg_rating  = $rating_cnt > 0 ? round( 2.5 + ( $rng->next_int( 0, 25 ) / 10.0 ), 2 ) : 0.00;
	$total_sales = $rng->next_int( 0, 400 );

	$wpdb->query(
		sprintf(
			"INSERT INTO {$wpdb->posts}
			(post_author, post_date, post_date_gmt, post_content, post_title, post_excerpt, post_status, comment_status, ping_status, post_name, post_modified, post_modified_gmt, post_parent, guid, menu_order, post_type)
			VALUES (1, %s, %s, %s, %s, %s, 'publish', 'open', 'closed', %s, %s, %s, 0, %s, 0, 'product')",
			$esc( $post_date ),
			$esc( $post_date ),
			$esc( $content ),
			$esc( $title ),
			$esc( $excerpt ),
			$esc( $slug ),
			$esc( $post_date ),
			$esc( $post_date ),
			$esc( 'http://127.0.0.1/?post_type=product&p=' . $idx )
		)
	);
	$parent_id = (int) $wpdb->insert_id;

	// Assign category, brand, material.
	$term_rel_rows[] = "({$parent_id}, {$pcat_term['tt_id']}, 0)";
	if ( $ccat_term ) {
		$term_rel_rows[] = "({$parent_id}, {$ccat_term['tt_id']}, 0)";
	}
	$term_rel_rows[] = "({$parent_id}, {$brand_term['tt_id']}, 0)";
	$term_rel_rows[] = "({$parent_id}, {$mat_term['tt_id']}, 0)";

	$parent_colors = array();
	$parent_sizes  = array();
	$var_records   = array(); // list of ['color'=>slug, 'size'=>slug, 'instock'=>bool, 'price'=>float]

	if ( ! $is_var ) {
		$simple_count++;
		$term_rel_rows[] = "({$parent_id}, {$pt_simple['tt_id']}, 0)";

		$col             = $rng->pick( $colors );
		$sz              = $rng->pick( $sizes );
		$parent_colors[] = $col;
		$parent_sizes[]  = $sz;
		$in_stock        = ( $rng->next_float() >= $oos_simple_rate );
		$stock_status    = $in_stock ? 'instock' : 'outofstock';
		$min_price       = (float) $base_price;
		$max_price       = (float) $base_price;

		$term_rel_rows[] = "({$parent_id}, {$col['tt_id']}, 0)";
		$term_rel_rows[] = "({$parent_id}, {$sz['tt_id']}, 0)";
		if ( ! $in_stock ) {
			$term_rel_rows[] = "({$parent_id}, {$vis_oos['tt_id']}, 0)";
		}

		$prod_attrs = serialize(
			array(
				'pa_color'    => array( 'name' => 'pa_color', 'value' => '', 'position' => 0, 'is_visible' => 1, 'is_variation' => 0, 'is_taxonomy' => 1 ),
				'pa_size'     => array( 'name' => 'pa_size', 'value' => '', 'position' => 1, 'is_visible' => 1, 'is_variation' => 0, 'is_taxonomy' => 1 ),
				'pa_material' => array( 'name' => 'pa_material', 'value' => '', 'position' => 2, 'is_visible' => 1, 'is_variation' => 0, 'is_taxonomy' => 1 ),
			)
		);

		$post_meta_rows[] = "({$parent_id}, '_sku', " . $esc( $sku ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_benchmark_ean', " . $esc( $ean ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_regular_price', " . $esc( (string) $base_price ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_price', " . $esc( (string) $base_price ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_stock_status', " . $esc( $stock_status ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_manage_stock', 'no')";
		$post_meta_rows[] = "({$parent_id}, '_wc_average_rating', " . $esc( number_format( $avg_rating, 2, '.', '' ) ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_wc_review_count', " . $esc( (string) $rating_cnt ) . ')';
		$post_meta_rows[] = "({$parent_id}, 'total_sales', " . $esc( (string) $total_sales ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_product_attributes', " . $esc( $prod_attrs ) . ')';

		$in_stock_int   = $in_stock ? 1 : 0;
		$meta_lookup[]  = sprintf(
			"(%d, %s, 0, 0, %.2f, %.2f, 0, NULL, %s, %d, %.2f, %d, 'taxable', '')",
			$parent_id,
			$esc( $sku ),
			$min_price,
			$max_price,
			$esc( $stock_status ),
			$rating_cnt,
			$avg_rating,
			$total_sales
		);
		$attr_lookup[]  = "({$parent_id}, {$parent_id}, 'pa_color', {$col['term_id']}, 0, {$in_stock_int})";
		$attr_lookup[]  = "({$parent_id}, {$parent_id}, 'pa_size', {$sz['term_id']}, 0, {$in_stock_int})";
		$attr_lookup[]  = "({$parent_id}, {$parent_id}, 'pa_material', {$mat_term['term_id']}, 0, {$in_stock_int})";
	} else {
		$variable_count++;
		$term_rel_rows[] = "({$parent_id}, {$pt_variable['tt_id']}, 0)";

		// Build 4-6 unique (color, size) variation combos.
		$combos  = array();
		$is_trap = ( $trap_built < $trap_target && isset( $color_by_slug['black'], $color_by_slug['navy'], $size_by_slug['m'], $size_by_slug['l'] ) );
		if ( $is_trap ) {
			$trap_built++;
			// Intentional variation-stock trap:
			//   black + m => OUT OF STOCK
			//   black + l => IN STOCK
			//   navy  + m => IN STOCK
			//   navy  + l => IN STOCK
			// Parent has color=black, color=navy, size=m, size=l, and parent stock=instock.
			// Only variation-aware filtering knows black+m is NOT buyable!
			$combos[] = array( $color_by_slug['black'], $size_by_slug['m'], false );
			$combos[] = array( $color_by_slug['black'], $size_by_slug['l'], true );
			$combos[] = array( $color_by_slug['navy'], $size_by_slug['m'], true );
			$combos[] = array( $color_by_slug['navy'], $size_by_slug['l'], true );
		} else {
			$num_vars    = $rng->next_int( $var_min, $var_max );
			$pick_colors = $rng->sample( $colors, min( 3, count( $colors ) ) );
			$pick_sizes  = $rng->sample( $sizes, min( 3, count( $sizes ) ) );
			$seen        = array();
			foreach ( $pick_colors as $c ) {
				foreach ( $pick_sizes as $s ) {
					if ( count( $combos ) >= $num_vars ) {
						break 2;
					}
					$k = $c['slug'] . '|' . $s['slug'];
					if ( ! isset( $seen[ $k ] ) ) {
						$seen[ $k ] = true;
						$combos[]   = array( $c, $s, $rng->next_float() >= $oos_var_rate );
					}
				}
			}
		}

		$used_colors   = array();
		$used_sizes    = array();
		$prices_seen   = array();
		$any_in_stock  = false;
		$var_min_price = PHP_FLOAT_MAX;
		$var_max_price = 0.0;

		foreach ( $combos as $v_idx => $combo ) {
			list( $vc, $vs, $v_instock ) = $combo;
			$variation_total++;
			$used_colors[ $vc['slug'] ] = $vc;
			$used_sizes[ $vs['slug'] ]  = $vs;
			if ( $v_instock ) {
				$any_in_stock = true;
			}
			$v_price       = (float) ( $base_price + ( $v_idx * 5 ) );
			$var_min_price = min( $var_min_price, $v_price );
			$var_max_price = max( $var_max_price, $v_price );
			$prices_seen[ (string) $v_price ] = $v_price;
			$v_sku         = sprintf( '%s-V%d', $sku, $v_idx + 1 );
			$v_status      = $v_instock ? 'instock' : 'outofstock';
			$v_title       = sprintf( '%s - %s, %s', $title, $vc['name'], $vs['name'] );
			$v_slug        = sprintf( '%s-v%d', $slug, $v_idx + 1 );

			$wpdb->query(
				sprintf(
					"INSERT INTO {$wpdb->posts}
					(post_author, post_date, post_date_gmt, post_content, post_title, post_excerpt, post_status, comment_status, ping_status, post_name, post_modified, post_modified_gmt, post_parent, guid, menu_order, post_type)
					VALUES (1, %s, %s, '', %s, '', 'publish', 'closed', 'closed', %s, %s, %s, %d, %s, %d, 'product_variation')",
					$esc( $post_date ),
					$esc( $post_date ),
					$esc( $v_title ),
					$esc( $v_slug ),
					$esc( $post_date ),
					$esc( $post_date ),
					$parent_id,
					$esc( 'http://127.0.0.1/?post_type=product_variation&p=' . $parent_id . '-' . ( $v_idx + 1 ) ),
					$v_idx
				)
			);
			$var_id = (int) $wpdb->insert_id;

			$post_meta_rows[] = "({$var_id}, '_sku', " . $esc( $v_sku ) . ')';
			$post_meta_rows[] = "({$var_id}, '_regular_price', " . $esc( (string) $v_price ) . ')';
			$post_meta_rows[] = "({$var_id}, '_price', " . $esc( (string) $v_price ) . ')';
			$post_meta_rows[] = "({$var_id}, '_stock_status', " . $esc( $v_status ) . ')';
			$post_meta_rows[] = "({$var_id}, '_manage_stock', 'no')";
			$post_meta_rows[] = "({$var_id}, 'attribute_pa_color', " . $esc( $vc['slug'] ) . ')';
			$post_meta_rows[] = "({$var_id}, 'attribute_pa_size', " . $esc( $vs['slug'] ) . ')';

			$v_instock_int = $v_instock ? 1 : 0;
			$meta_lookup[] = sprintf(
				"(%d, %s, 0, 0, %.2f, %.2f, 0, NULL, %s, 0, 0.00, 0, 'taxable', '')",
				$var_id,
				$esc( $v_sku ),
				$v_price,
				$v_price,
				$esc( $v_status )
			);
			$attr_lookup[] = "({$var_id}, {$parent_id}, 'pa_color', {$vc['term_id']}, 1, {$v_instock_int})";
			$attr_lookup[] = "({$var_id}, {$parent_id}, 'pa_size', {$vs['term_id']}, 1, {$v_instock_int})";

			$var_records[] = array(
				'color'   => $vc['slug'],
				'size'    => $vs['slug'],
				'instock' => $v_instock,
				'price'   => $v_price,
			);
		}

		$parent_colors = array_values( $used_colors );
		$parent_sizes  = array_values( $used_sizes );
		foreach ( $parent_colors as $c ) {
			$term_rel_rows[] = "({$parent_id}, {$c['tt_id']}, 0)";
		}
		foreach ( $parent_sizes as $s ) {
			$term_rel_rows[] = "({$parent_id}, {$s['tt_id']}, 0)";
		}

		$in_stock     = $any_in_stock;
		$stock_status = $in_stock ? 'instock' : 'outofstock';
		if ( ! $in_stock ) {
			$term_rel_rows[] = "({$parent_id}, {$vis_oos['tt_id']}, 0)";
		}
		$min_price = $var_min_price;
		$max_price = $var_max_price;

		$prod_attrs = serialize(
			array(
				'pa_color'    => array( 'name' => 'pa_color', 'value' => '', 'position' => 0, 'is_visible' => 1, 'is_variation' => 1, 'is_taxonomy' => 1 ),
				'pa_size'     => array( 'name' => 'pa_size', 'value' => '', 'position' => 1, 'is_visible' => 1, 'is_variation' => 1, 'is_taxonomy' => 1 ),
				'pa_material' => array( 'name' => 'pa_material', 'value' => '', 'position' => 2, 'is_visible' => 1, 'is_variation' => 0, 'is_taxonomy' => 1 ),
			)
		);

		$post_meta_rows[] = "({$parent_id}, '_sku', " . $esc( $sku ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_benchmark_ean', " . $esc( $ean ) . ')';
		foreach ( $prices_seen as $p_val ) {
			$post_meta_rows[] = "({$parent_id}, '_price', " . $esc( (string) $p_val ) . ')';
		}
		$post_meta_rows[] = "({$parent_id}, '_stock_status', " . $esc( $stock_status ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_manage_stock', 'no')";
		$post_meta_rows[] = "({$parent_id}, '_wc_average_rating', " . $esc( number_format( $avg_rating, 2, '.', '' ) ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_wc_review_count', " . $esc( (string) $rating_cnt ) . ')';
		$post_meta_rows[] = "({$parent_id}, 'total_sales', " . $esc( (string) $total_sales ) . ')';
		$post_meta_rows[] = "({$parent_id}, '_product_attributes', " . $esc( $prod_attrs ) . ')';

		$in_stock_int  = $in_stock ? 1 : 0;
		$meta_lookup[] = sprintf(
			"(%d, %s, 0, 0, %.2f, %.2f, 0, NULL, %s, %d, %.2f, %d, 'taxable', '')",
			$parent_id,
			$esc( $sku ),
			$min_price,
			$max_price,
			$esc( $stock_status ),
			$rating_cnt,
			$avg_rating,
			$total_sales
		);
		$attr_lookup[] = "({$parent_id}, {$parent_id}, 'pa_material', {$mat_term['term_id']}, 0, {$in_stock_int})";
	}

	$products_summary[] = array(
		'id'         => $parent_id,
		'title'      => $title,
		'sku'        => $sku,
		'type'       => $is_var ? 'variable' : 'simple',
		'cats'       => $ccat_term ? array( $pcat_slug, $ccat_term['slug'] ) : array( $pcat_slug ),
		'brand'      => $brand_term['slug'],
		'colors'     => array_map( static fn( $t ) => $t['slug'], $parent_colors ),
		'sizes'      => array_map( static fn( $t ) => $t['slug'], $parent_sizes ),
		'min_price'  => $min_price,
		'max_price'  => $max_price,
		'instock'    => $in_stock,
		'variations' => $var_records,
		'post_date'  => $post_date,
	);

	if ( 0 === $idx % $batch_size ) {
		$flush_batches();
		$wpdb->query( 'COMMIT' );
		if ( 0 === $idx % 2000 || $idx === $total_parents ) {
			WP_CLI::log( sprintf( '  Inserted %d / %d parent products (variations so far: %d)...', $idx, $total_parents, $variation_total ) );
		}
	}
}

$flush_batches();
$wpdb->query( 'COMMIT' );
$wpdb->query( 'SET unique_checks = 1' );
$wpdb->query( 'SET autocommit = 1' );

// 6. Recompute taxonomy term counts accurately in SQL.
WP_CLI::log( 'Updating taxonomy term counts...' );
$wpdb->query(
	"UPDATE {$wpdb->term_taxonomy} tt
	 SET count = (
		SELECT COUNT(*) FROM {$wpdb->term_relationships} tr
		INNER JOIN {$wpdb->posts} p ON p.ID = tr.object_id
		WHERE tr.term_taxonomy_id = tt.term_taxonomy_id AND p.post_status = 'publish'
	 )"
);

wp_cache_flush();
wc_delete_product_transients();

// 7. Spot-check generated products via real WooCommerce wc_get_product() API.
$sample_simple = null;
$sample_var    = null;
foreach ( $products_summary as $ps ) {
	if ( 'simple' === $ps['type'] && null === $sample_simple ) {
		$sample_simple = $ps['id'];
	}
	if ( 'variable' === $ps['type'] && null === $sample_var ) {
		$sample_var = $ps['id'];
	}
	if ( $sample_simple && $sample_var ) {
		break;
	}
}
$wc_simple = wc_get_product( $sample_simple );
$wc_var    = wc_get_product( $sample_var );
if ( ! $wc_simple || ! $wc_simple->is_type( 'simple' ) ) {
	WP_CLI::error( "WooCommerce integrity check failed for simple product {$sample_simple}" );
}
if ( ! $wc_var || ! $wc_var->is_type( 'variable' ) || count( $wc_var->get_children() ) < 4 ) {
	WP_CLI::error( "WooCommerce integrity check failed for variable product {$sample_var}" );
}
WP_CLI::log(
	sprintf(
		'WC API integrity PASS: simple #%d (%s, price=%s), variable #%d (%s, children=%d, min=%s)',
		$sample_simple,
		$wc_simple->get_sku(),
		$wc_simple->get_price(),
		$sample_var,
		$wc_var->get_sku(),
		count( $wc_var->get_children() ),
		$wc_var->get_variation_price( 'min' )
	)
);

// 8. Compute exact mathematical ground truth for every scenario.
$matches_filters = static function ( array $p, array $filters, bool $strict_variation_stock = true ): bool {
	if ( ! empty( $filters['product_cat'] ) && empty( array_intersect( $p['cats'], $filters['product_cat'] ) ) ) {
		return false;
	}
	if ( ! empty( $filters['product_brand'] ) && ! in_array( $p['brand'], $filters['product_brand'], true ) ) {
		return false;
	}
	if ( ! empty( $filters['price'] ) ) {
		$lo = (float) $filters['price'][0];
		$hi = (float) $filters['price'][1];
		if ( $p['max_price'] < $lo || $p['min_price'] > $hi ) {
			return false;
		}
	}
	$want_stock = ! empty( $filters['stock'] ) && in_array( 'instock', $filters['stock'], true );
	$want_col   = ! empty( $filters['color'] ) ? $filters['color'] : array();
	$want_sz    = ! empty( $filters['size'] ) ? $filters['size'] : array();

	if ( 'variable' === $p['type'] && $strict_variation_stock && ( ! empty( $want_col ) || ! empty( $want_sz ) ) ) {
		$hit = false;
		foreach ( $p['variations'] as $v ) {
			if ( ! empty( $want_col ) && ! in_array( $v['color'], $want_col, true ) ) {
				continue;
			}
			if ( ! empty( $want_sz ) && ! in_array( $v['size'], $want_sz, true ) ) {
				continue;
			}
			if ( $want_stock && ! $v['instock'] ) {
				continue;
			}
			$hit = true;
			break;
		}
		if ( ! $hit ) {
			return false;
		}
	} else {
		if ( ! empty( $want_col ) && empty( array_intersect( $p['colors'], $want_col ) ) ) {
			return false;
		}
		if ( ! empty( $want_sz ) && empty( array_intersect( $p['sizes'], $want_sz ) ) ) {
			return false;
		}
		if ( $want_stock && ! $p['instock'] ) {
			return false;
		}
	}
	return true;
};

$ground_truth = array(
	'schema_version'   => 1,
	'profile'          => $profile_name,
	'seed'             => $seed,
	'generator_sha256' => hash_file( 'sha256', __FILE__ ),
	'generated_at_utc' => gmdate( 'c' ),
	'duration_seconds' => round( microtime( true ) - $start_time, 2 ),
	'counts'           => array(
		'parent_products'   => $total_parents,
		'simple_products'   => $simple_count,
		'variable_products' => $variable_count,
		'variations'        => $variation_total,
		'variation_traps'   => $trap_built,
		'categories'        => count( $cat_parents ) + array_sum( array_map( 'count', $cat_children ) ),
		'brands'            => count( $brands ),
		'colors'            => count( $colors ),
		'sizes'             => count( $sizes ),
	),
	'scenarios'        => array(),
);

foreach ( $scenarios_cfg['scenarios'] as $sc ) {
	$sid     = $sc['id'];
	$filters = $sc['filters'] ?? array();
	$search  = trim( (string) ( $sc['search'] ?? '' ) );
	$orderby = (string) ( $sc['orderby'] ?? 'date' );
	$page    = max( 1, (int) ( $sc['page'] ?? 1 ) );

	$strict_hits = array();
	$parent_hits = array();
	foreach ( $products_summary as $p ) {
		if ( '' !== $search && false === stripos( $p['title'], $search ) ) {
			continue;
		}
		if ( $matches_filters( $p, $filters, true ) ) {
			$strict_hits[] = $p;
		}
		if ( $matches_filters( $p, $filters, false ) ) {
			$parent_hits[] = $p;
		}
	}

	// Compute disjunctive brand counts (drop product_brand filter, keep others).
	$brand_filters = $filters;
	unset( $brand_filters['product_brand'] );
	$disjunctive_brands = array();
	foreach ( $products_summary as $p ) {
		if ( '' !== $search && false === stripos( $p['title'], $search ) ) {
			continue;
		}
		if ( $matches_filters( $p, $brand_filters, true ) ) {
			$b                         = $p['brand'];
			$disjunctive_brands[ $b ] = ( $disjunctive_brands[ $b ] ?? 0 ) + 1;
		}
	}
	arsort( $disjunctive_brands );

	// Sort hits for deterministic page IDs check.
	usort(
		$strict_hits,
		static function ( $a, $b ) use ( $orderby ): int {
			if ( 'price' === $orderby ) {
				$cmp = $a['min_price'] <=> $b['min_price'];
				return 0 !== $cmp ? $cmp : ( $a['id'] <=> $b['id'] );
			}
			// Default date DESC, ID DESC (WordPress default).
			$cmp = strcmp( $b['post_date'], $a['post_date'] );
			return 0 !== $cmp ? $cmp : ( $b['id'] <=> $a['id'] );
		}
	);
	$offset   = ( $page - 1 ) * 12;
	$page_ids = array_map( static fn( $p ) => $p['id'], array_slice( $strict_hits, $offset, 12 ) );

	$ground_truth['scenarios'][ $sid ] = array(
		'total_strict_variation'     => count( $strict_hits ),
		'total_parent_level'         => count( $parent_hits ),
		'page_ids_strict'            => $page_ids,
		'top_disjunctive_brands'     => array_slice( $disjunctive_brands, 0, 10, true ),
		'anchor_disjunctive_brands'  => array(
			'alpine-pro'  => $disjunctive_brands['alpine-pro'] ?? 0,
			'nordic-peak' => $disjunctive_brands['nordic-peak'] ?? 0,
			'bergwerk'    => $disjunctive_brands['bergwerk'] ?? 0,
		),
	);
}

$gt_dir = dirname( $gt_out_path );
if ( ! is_dir( $gt_dir ) ) {
	mkdir( $gt_dir, 0775, true );
}
if ( false === file_put_contents( $gt_out_path, json_encode( $ground_truth, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES ) . "\n" ) ) {
	WP_CLI::error( "Failed writing ground truth to {$gt_out_path}" );
}

WP_CLI::success(
	sprintf(
		'Generated %d parents (%d simple, %d variable, %d variations, %d variation-stock traps) in %.2fs. Ground truth: %s',
		$total_parents,
		$simple_count,
		$variable_count,
		$variation_total,
		$trap_built,
		microtime( true ) - $start_time,
		$gt_out_path
	)
);
