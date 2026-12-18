<?php
/**
 * Plugin Name: Recipe Book Manager — One-Time Exporter
 * Description: Read-only tool to export Recipe Book Manager data (ingredients, recipes, pantry, and pantry history) to a JSON file for migration to the standalone Recipe Manager CT app. Safe to deactivate and delete after export.
 * Version: 1.0.0
 * Author: Recipe Manager CT
 */

if (!defined('ABSPATH')) {
    exit;
}

class RecipeBookExporter {

    public function __construct() {
        add_action('admin_menu', array($this, 'register_tools_page'));
        add_action('admin_post_rbm_export_json', array($this, 'handle_export_download'));
    }

    public function register_tools_page() {
        add_management_page(
            'Export Recipe Book Data',
            'Export Recipe Book',
            'manage_options',
            'rbm-export-data',
            array($this, 'render_tools_page')
        );
    }

    private function table_exists($table_name) {
        global $wpdb;
        $found = $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $table_name));
        return $found === $table_name;
    }

    private function count_rows($table_name, $user_id = 0, $user_col = 'user_id') {
        global $wpdb;
        if (!$this->table_exists($table_name)) {
            return 0;
        }
        if ($user_id > 0 && $user_col) {
            return (int) $wpdb->get_var(
                $wpdb->prepare("SELECT COUNT(*) FROM `{$table_name}` WHERE `{$user_col}` = %d", $user_id)
            );
        }
        return (int) $wpdb->get_var("SELECT COUNT(*) FROM `{$table_name}`");
    }

    private function count_recipes($user_id = 0) {
        global $wpdb;
        if ($user_id > 0) {
            return (int) $wpdb->get_var(
                $wpdb->prepare(
                    "SELECT COUNT(*) FROM `{$wpdb->posts}` WHERE post_type = 'recipe' AND post_status NOT IN ('trash', 'auto-draft') AND post_author = %d",
                    $user_id
                )
            );
        }
        return (int) $wpdb->get_var(
            "SELECT COUNT(*) FROM `{$wpdb->posts}` WHERE post_type = 'recipe' AND post_status NOT IN ('trash', 'auto-draft')"
        );
    }

    public function render_tools_page() {
        if (!current_user_can('manage_options')) {
            wp_die('You do not have permission to access this page.');
        }

        global $wpdb;
        $selected_user = isset($_GET['wp_user_id']) ? intval($_GET['wp_user_id']) : 0;
        $users = get_users(array('fields' => array('ID', 'user_login', 'display_name')));

        $ing_count     = $this->count_rows($wpdb->prefix . 'ingredient_database', $selected_user);
        $recipe_count  = $this->count_recipes($selected_user);
        $pantry_count  = $this->count_rows($wpdb->prefix . 'pantry_items', $selected_user);
        $history_count = $this->count_rows($wpdb->prefix . 'pantry_history', $selected_user);

        ?>
        <div class="wrap">
            <h1>Export Recipe Book Manager Data</h1>
            <p>
                This read-only exporter packages your ingredients, recipes, instructions, pantry stock,
                and pantry history into a single JSON file ready to import into your standalone
                <strong>Recipe Manager CT</strong> app (<em>Settings &rarr; Import WordPress Data</em>).
            </p>

            <form method="get" action="<?php echo esc_url(admin_url('tools.php')); ?>" style="margin: 16px 0;">
                <input type="hidden" name="page" value="rbm-export-data">
                <label for="wp_user_id"><strong>Filter by WordPress User:</strong></label>
                <select name="wp_user_id" id="wp_user_id" onchange="this.form.submit()">
                    <option value="0" <?php selected($selected_user, 0); ?>>All users (recommended for single-user migration)</option>
                    <?php foreach ($users as $u) : ?>
                        <option value="<?php echo intval($u->ID); ?>" <?php selected($selected_user, intval($u->ID)); ?>>
                            <?php echo esc_html($u->display_name . ' (' . $u->user_login . ', ID ' . $u->ID . ')'); ?>
                        </option>
                    <?php endforeach; ?>
                </select>
                <noscript><button type="submit" class="button">Update Preview</button></noscript>
            </form>

            <table class="widefat striped" style="max-width: 520px; margin-bottom: 20px;">
                <thead>
                    <tr>
                        <th>Data Section</th>
                        <th>Records Found</th>
                    </tr>
                </thead>
                <tbody>
                    <tr>
                        <td>Ingredients (<code><?php echo esc_html($wpdb->prefix . 'ingredient_database'); ?></code>)</td>
                        <td><strong><?php echo intval($ing_count); ?></strong></td>
                    </tr>
                    <tr>
                        <td>Recipes (<code>post_type = 'recipe'</code>)</td>
                        <td><strong><?php echo intval($recipe_count); ?></strong></td>
                    </tr>
                    <tr>
                        <td>Pantry Stock (<code><?php echo esc_html($wpdb->prefix . 'pantry_items'); ?></code>)</td>
                        <td><strong><?php echo intval($pantry_count); ?></strong></td>
                    </tr>
                    <tr>
                        <td>Pantry History (<code><?php echo esc_html($wpdb->prefix . 'pantry_history'); ?></code>)</td>
                        <td><strong><?php echo intval($history_count); ?></strong></td>
                    </tr>
                </tbody>
            </table>

            <form method="post" action="<?php echo esc_url(admin_url('admin-post.php')); ?>">
                <input type="hidden" name="action" value="rbm_export_json">
                <input type="hidden" name="wp_user_id" value="<?php echo intval($selected_user); ?>">
                <?php wp_nonce_field('rbm_export_json_action', 'rbm_export_nonce'); ?>
                <button type="submit" class="button button-primary button-hero">
                    Download JSON Export
                </button>
            </form>

            <p style="margin-top: 20px; color: #666;">
                Once you have downloaded the JSON file and verified the import in your new app,
                you can safely deactivate and delete this exporter plugin.
            </p>
        </div>
        <?php
    }

    public function handle_export_download() {
        if (!current_user_can('manage_options')) {
            wp_die('Unauthorized', 403);
        }
        check_admin_referer('rbm_export_json_action', 'rbm_export_nonce');

        global $wpdb;
        $user_id = isset($_POST['wp_user_id']) ? intval($_POST['wp_user_id']) : 0;

        $export = array(
            'format_version' => 1,
            'exported_at'    => gmdate('Y-m-d\TH:i:s\Z'),
            'source_site'    => get_site_url(),
            'wp_user_filter' => $user_id > 0 ? $user_id : 'all',
            'ingredients'    => array(),
            'recipes'        => array(),
            'pantry_items'   => array(),
            'pantry_history' => array(),
        );

        // 1. Ingredients
        $ing_table = $wpdb->prefix . 'ingredient_database';
        if ($this->table_exists($ing_table)) {
            if ($user_id > 0) {
                $rows = $wpdb->get_results(
                    $wpdb->prepare("SELECT * FROM `{$ing_table}` WHERE user_id = %d ORDER BY id ASC", $user_id),
                    ARRAY_A
                );
            } else {
                $rows = $wpdb->get_results("SELECT * FROM `{$ing_table}` ORDER BY id ASC", ARRAY_A);
            }
            $export['ingredients'] = is_array($rows) ? $rows : array();
        }

        // 2. Recipes + meta + ingredients + instructions
        if ($user_id > 0) {
            $recipe_posts = $wpdb->get_results(
                $wpdb->prepare(
                    "SELECT ID, post_title, post_author, post_date_gmt FROM `{$wpdb->posts}`
                     WHERE post_type = 'recipe' AND post_status NOT IN ('trash', 'auto-draft') AND post_author = %d
                     ORDER BY ID ASC",
                    $user_id
                ),
                ARRAY_A
            );
        } else {
            $recipe_posts = $wpdb->get_results(
                "SELECT ID, post_title, post_author, post_date_gmt FROM `{$wpdb->posts}`
                 WHERE post_type = 'recipe' AND post_status NOT IN ('trash', 'auto-draft')
                 ORDER BY ID ASC",
                ARRAY_A
            );
        }

        $meta_table  = $wpdb->prefix . 'recipe_meta';
        $ri_table    = $wpdb->prefix . 'recipe_ingredients';
        $instr_table = $wpdb->prefix . 'recipe_instructions';

        $has_meta  = $this->table_exists($meta_table);
        $has_ri    = $this->table_exists($ri_table);
        $has_instr = $this->table_exists($instr_table);

        foreach ((array) $recipe_posts as $post) {
            $rid = intval($post['ID']);
            $meta = $has_meta
                ? $wpdb->get_row($wpdb->prepare("SELECT * FROM `{$meta_table}` WHERE recipe_id = %d", $rid), ARRAY_A)
                : null;
            $ings = $has_ri
                ? $wpdb->get_results($wpdb->prepare("SELECT * FROM `{$ri_table}` WHERE recipe_id = %d ORDER BY id ASC", $rid), ARRAY_A)
                : array();
            $instrs = $has_instr
                ? $wpdb->get_results($wpdb->prepare("SELECT * FROM `{$instr_table}` WHERE recipe_id = %d ORDER BY step_number ASC, id ASC", $rid), ARRAY_A)
                : array();

            $export['recipes'][] = array(
                'wp_post_id'   => $rid,
                'name'         => html_entity_decode($post['post_title'], ENT_QUOTES | ENT_HTML5, 'UTF-8'),
                'created_at'   => $post['post_date_gmt'],
                'meta'         => $meta ? $meta : array(),
                'ingredients'  => is_array($ings) ? $ings : array(),
                'instructions' => is_array($instrs) ? $instrs : array(),
            );
        }

        // 3. Pantry items
        $pantry_table = $wpdb->prefix . 'pantry_items';
        if ($this->table_exists($pantry_table)) {
            if ($user_id > 0) {
                $rows = $wpdb->get_results(
                    $wpdb->prepare("SELECT * FROM `{$pantry_table}` WHERE user_id = %d ORDER BY id ASC", $user_id),
                    ARRAY_A
                );
            } else {
                $rows = $wpdb->get_results("SELECT * FROM `{$pantry_table}` ORDER BY id ASC", ARRAY_A);
            }
            $export['pantry_items'] = is_array($rows) ? $rows : array();
        }

        // 4. Pantry history
        $history_table = $wpdb->prefix . 'pantry_history';
        if ($this->table_exists($history_table)) {
            if ($user_id > 0) {
                $rows = $wpdb->get_results(
                    $wpdb->prepare("SELECT * FROM `{$history_table}` WHERE user_id = %d ORDER BY created_at ASC, id ASC", $user_id),
                    ARRAY_A
                );
            } else {
                $rows = $wpdb->get_results("SELECT * FROM `{$history_table}` ORDER BY created_at ASC, id ASC", ARRAY_A);
            }
            $export['pantry_history'] = is_array($rows) ? $rows : array();
        }

        $filename = 'recipe-book-export-' . gmdate('Y-m-d') . '.json';
        nocache_headers();
        header('Content-Type: application/json; charset=utf-8');
        header('Content-Disposition: attachment; filename="' . $filename . '"');

        echo wp_json_encode($export, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE);
        exit;
    }
}

new RecipeBookExporter();
