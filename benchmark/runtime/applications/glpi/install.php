<?php
declare(strict_types=1);
require __DIR__ . '/common.php';

try {
    umask(0077);
    $options = custom_glpi_options(true);
    $private = custom_glpi_private($options['private']);
    define('GLPI_ROOT', CUSTOM_GLPI_ROOT);
    require CUSTOM_GLPI_ROOT . '/inc/based_config.php';
    $config = GLPI_CONFIG_DIR . '/config_db.php';
    if (file_exists($config)) {
        throw new CustomGlpiError('Install requires an empty configuration volume; use restore for existing databases');
    }
    $db = $private['db'];
    $host = $db['host'] . ':' . (int) ($db['port'] ?? 3306);
    if (!DBConnection::createMainConfig($host, $db['user'], $db['password'], $db['name'], false, false, true, false, false, false)) {
        throw new CustomGlpiError('Cannot write database configuration');
    }
    chmod($config, 0600);
    $command = [PHP_BINARY, CUSTOM_GLPI_ROOT . '/bin/console', 'db:install', '--default-language=en_GB', '--no-telemetry', '--no-interaction', '--quiet'];
    $process = proc_open($command, [0 => ['file', '/dev/null', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w']], $pipes, CUSTOM_GLPI_ROOT);
    if (!is_resource($process)) {
        throw new CustomGlpiError('Cannot start official installer');
    }
    stream_get_contents($pipes[1]);
    stream_get_contents($pipes[2]);
    fclose($pipes[1]);
    fclose($pipes[2]);
    $exit = proc_close($process);
    if ($exit !== 0) {
        throw new CustomGlpiError('Official database installation failed');
    }
    $process = proc_open([PHP_BINARY, CUSTOM_GLPI_ROOT . '/bin/console', 'database:enable_timezones', '--no-interaction', '--quiet'], [0 => ['file', '/dev/null', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w']], $pipes, CUSTOM_GLPI_ROOT);
    if (!is_resource($process)) {
        throw new CustomGlpiError('Cannot start official timezone configuration');
    }
    stream_get_contents($pipes[1]);
    stream_get_contents($pipes[2]);
    fclose($pipes[1]);
    fclose($pipes[2]);
    if (proc_close($process) !== 0) {
        throw new CustomGlpiError('Named database timezones must be loaded before GLPI installation');
    }
    custom_glpi_write($options['output'], ['status' => 'installed', 'version' => CUSTOM_GLPI_VERSION, 'default_language' => 'en_GB', 'timezone_usage_enabled' => true, 'telemetry_enabled' => false, 'existing_database_overwrite_allowed' => false, 'credentials_logged' => false]);
} catch (Throwable $error) {
    custom_glpi_fail($error);
}
