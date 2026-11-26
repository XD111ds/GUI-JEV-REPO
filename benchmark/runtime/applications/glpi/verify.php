<?php
declare(strict_types=1);
require __DIR__ . '/common.php';

try {
    $options = custom_glpi_options(false);
    custom_glpi_include();
    custom_glpi_write($options['output'], ['status' => 'configuration_verified', 'read_only_database_check' => true] + custom_glpi_inventory());
} catch (Throwable $error) {
    custom_glpi_fail($error);
}
