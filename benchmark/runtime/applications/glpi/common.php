<?php
declare(strict_types=1);

const CUSTOM_GLPI_NAMES = ['alex', 'blake', 'casey', 'drew', 'erin', 'fran', 'gray', 'harper'];
const CUSTOM_GLPI_VERSION = '10.0.28';
const CUSTOM_GLPI_ROOT = '/var/www/glpi';
const CUSTOM_GLPI_BUSINESS_CRON_TYPES = ['Ticket', 'SlaLevel_Ticket', 'OlaLevel_Ticket', 'CommonITILRecurrentCron', 'MailCollector', 'QueuedNotification', 'PlanningRecall', 'SavedSearch_Alert', 'Telemetry', 'CartridgeItem', 'ConsumableItem', 'SoftwareLicense', 'Contract', 'Infocom', 'ReservationItem', 'Certificate', 'Domain', 'User', 'Glpi\\Marketplace\\Controller'];

final class CustomGlpiError extends RuntimeException {}

function custom_glpi_options(bool $needsPrivate): array
{
    $options = getopt('', $needsPrivate ? ['private:', 'output:'] : ['output:']);
    if (!isset($options['output']) || ($needsPrivate && !isset($options['private']))) {
        throw new CustomGlpiError('Required options: --output and, for initialization, --private');
    }
    return $options;
}

function custom_glpi_private(string $path): array
{
    if ((fileperms($path) & 0077) !== 0) {
        throw new CustomGlpiError('Private input must not be group/world accessible');
    }
    $private = json_decode(file_get_contents($path), true, 512, JSON_THROW_ON_ERROR);
    $names = array_keys($private['users']);
    sort($names);
    $expected = CUSTOM_GLPI_NAMES;
    sort($expected);
    if ($names !== $expected) {
        throw new CustomGlpiError('Exactly eight configured logical users are required');
    }
    foreach (CUSTOM_GLPI_NAMES as $name) {
        if (!is_string($private['users'][$name]['password']) || strlen($private['users'][$name]['password']) < 16) {
            throw new CustomGlpiError('Each test user requires a generated password of at least 16 characters');
        }
    }
    foreach (['host', 'name', 'user', 'password'] as $key) {
        if (!is_string($private['db'][$key]) || $private['db'][$key] === '') {
            throw new CustomGlpiError('Incomplete database configuration');
        }
    }
    if ($private['origin'] !== 'http://glpi.test') {
        throw new CustomGlpiError('The isolated application origin must be http://glpi.test');
    }
    return $private;
}

function custom_glpi_include(): void
{
    global $CFG_GLPI, $DB, $GLPI, $GLPI_CACHE;
    define('GLPI_ROOT', CUSTOM_GLPI_ROOT);
    $_SERVER['PHP_SELF'] = '/custom-osworld-cli';
    require CUSTOM_GLPI_ROOT . '/inc/includes.php';
    if (GLPI_VERSION !== CUSTOM_GLPI_VERSION) {
        throw new CustomGlpiError('Unexpected GLPI version');
    }
}

function custom_glpi_business_cron(array $row): bool
{
    return in_array($row['itemtype'], CUSTOM_GLPI_BUSINESS_CRON_TYPES, true)
        || ($row['itemtype'] === 'CronTask' && in_array($row['name'], ['checkupdate', 'watcher'], true));
}

function custom_glpi_inventory(): array
{
    global $DB, $CFG_GLPI;
    $users = iterator_to_array($DB->request(['SELECT' => ['id', 'name', 'realname', 'language', 'timezone', 'is_active', 'is_deleted', 'profiles_id'], 'FROM' => 'glpi_users', 'ORDER' => 'id']));
    $active = array_values(array_filter($users, static fn(array $row): bool => (int) $row['is_active'] === 1 && (int) $row['is_deleted'] === 0));
    $names = array_column($active, 'name');
    sort($names);
    $expected = CUSTOM_GLPI_NAMES;
    sort($expected);
    if ($names !== $expected) {
        throw new CustomGlpiError('Active user inventory differs from the eight configured members');
    }
    foreach ($active as $user) {
        $language = $user['language'] ?? $CFG_GLPI['language'];
        if ($language !== 'en_GB' || $user['timezone'] !== 'Asia/Hong_Kong') {
            throw new CustomGlpiError('User language/timezone differs from the baseline');
        }
        if ((int) $user['profiles_id'] !== ($user['name'] === 'alex' ? 4 : 6)) {
            throw new CustomGlpiError('Unexpected default profile for a business user');
        }
    }
    foreach ($users as $user) {
        if (!in_array($user['name'], CUSTOM_GLPI_NAMES, true)) {
            if ((int) $user['is_active'] !== 0 || (int) countElementsInTable('glpi_profiles_users', ['users_id' => $user['id']]) !== 0) {
                throw new CustomGlpiError('A stock user still has activity or authorizations');
            }
        }
    }
    $logical = [];
    foreach ($active as $user) {
        $logical[$user['name']] = ['id' => (int) $user['id'], 'display_name' => $user['realname'], 'default_profile_id' => (int) $user['profiles_id'], 'stored_language' => $user['language'], 'effective_language' => $user['language'] ?? $CFG_GLPI['language'], 'timezone' => $user['timezone']];
    }
    if ($logical['alex']['default_profile_id'] !== 4 || $logical['blake']['default_profile_id'] !== 6) {
        throw new CustomGlpiError('Administrator/operator profile separation changed');
    }
    $rights = ProfileRight::getProfileRights(6);
    $validation = TicketValidation::CREATEREQUEST | TicketValidation::CREATEINCIDENT | TicketValidation::VALIDATEREQUEST | TicketValidation::VALIDATEINCIDENT;
    if (((int) $rights['ticketvalidation'] & $validation) !== $validation || ((int) $rights['ticket'] & Ticket::ASSIGN) === 0) {
        throw new CustomGlpiError('Operator lacks the configured assignment/approval rights');
    }
    $configNames = ['language', 'timezone', 'url_base', 'use_notifications', 'enable_api'];
    $configuration = [];
    foreach ($DB->request(['SELECT' => ['name', 'value'], 'FROM' => 'glpi_configs', 'WHERE' => ['context' => 'core', 'name' => $configNames]]) as $row) {
        $configuration[$row['name']] = $row['value'];
    }
    if ($configuration['language'] !== 'en_GB' || $configuration['timezone'] !== 'Asia/Hong_Kong' || (int) $configuration['use_notifications'] !== 0 || !$DB->use_timezones) {
        throw new CustomGlpiError('Global language, timezone or notification configuration changed');
    }
    $entity = Entity::getById(0);
    foreach (['auto_assign_mode', 'autoclose_delay', 'autopurge_delay', 'notclosed_delay'] as $key) {
        if ((int) $entity->fields[$key] !== Entity::CONFIG_NEVER) {
            throw new CustomGlpiError('Automatic entity behavior is enabled: ' . $key);
        }
    }
    $jobs = iterator_to_array($DB->request(['SELECT' => ['id', 'itemtype', 'name', 'state', 'mode'], 'FROM' => 'glpi_crontasks', 'ORDER' => 'id']));
    foreach ($jobs as $job) {
        if (custom_glpi_business_cron($job) && (int) $job['state'] !== CronTask::STATE_DISABLE) {
            throw new CustomGlpiError('A business automatic action remains enabled');
        }
    }
    $rules = iterator_to_array($DB->request(['SELECT' => ['id', 'sub_type', 'name', 'is_active'], 'FROM' => 'glpi_rules', 'WHERE' => ['sub_type' => ['RuleTicket', 'RuleMailCollector']], 'ORDER' => 'id']));
    foreach ($rules as $rule) {
        if ((int) $rule['is_active'] !== 0) {
            throw new CustomGlpiError('A ticket/mail business rule remains enabled');
        }
    }
    $structures = [];
    foreach (['glpi_groups' => ['id', 'name', 'is_assign'], 'glpi_itilcategories' => ['id', 'name', 'groups_id'], 'glpi_solutiontemplates' => ['id', 'name', 'solutiontypes_id'], 'glpi_tickettemplates' => ['id', 'name']] as $table => $fields) {
        $structures[$table] = iterator_to_array($DB->request(['SELECT' => $fields, 'FROM' => $table, 'ORDER' => 'id']));
    }
    $template = new TicketTemplate();
    if (!$template->getFromDBByCrit(['name' => 'Task Baseline', 'entities_id' => 0])) {
        throw new CustomGlpiError('Task ticket template is missing');
    }
    $mandatory = iterator_to_array($DB->request(['FROM' => 'glpi_tickettemplatemandatoryfields', 'WHERE' => ['tickettemplates_id' => $template->getID()]]));
    if (count($mandatory) !== 0 || (int) $entity->fields['tickettemplates_id'] !== (int) $template->getID()) {
        throw new CustomGlpiError('Task template has extra mandatory fields or is not the entity default');
    }
    $counts = [];
    foreach (['glpi_tickets', 'glpi_ticketvalidations', 'glpi_changes', 'glpi_problems'] as $table) {
        $counts[$table] = countElementsInTable($table);
    }
    return ['version' => GLPI_VERSION, 'database_timezone_usage' => (bool) $DB->use_timezones, 'php_timezone' => date_default_timezone_get(), 'users' => $logical, 'active_user_count' => count($active), 'administrator' => 'alex', 'task_operator' => 'blake', 'inactive_builtin_users' => array_values(array_filter($users, static fn(array $row): bool => !in_array($row['name'], CUSTOM_GLPI_NAMES, true))), 'operator_rights' => ['ticket' => (int) $rights['ticket'], 'ticketvalidation' => (int) $rights['ticketvalidation'], 'solutiontemplate' => (int) $rights['solutiontemplate']], 'configuration' => $configuration, 'entity' => array_intersect_key($entity->fields, array_flip(['id', 'name', 'auto_assign_mode', 'autoclose_delay', 'autopurge_delay', 'notclosed_delay', 'inquest_rate', 'tickettemplates_id'])), 'automatic_actions' => $jobs, 'ticket_mail_rules' => $rules, 'structures' => $structures, 'task_template_mandatory_fields' => $mandatory, 'task_data_counts' => $counts, 'native_approval_policy' => ['acceptance_comment_required' => false, 'refusal_comment_required' => true, 'source' => 'src/CommonITILValidation.php::prepareInputForUpdate'], 'gui_approval_tested' => false, 'gui_solution_template_tested' => false, 'gui_dates_tested' => false, 'full_release_verified' => false];
}

function custom_glpi_admin_session(int $id): void
{
    $admin = new User();
    if (!$admin->getFromDB($id)) {
        throw new CustomGlpiError('Bootstrap administrator does not exist');
    }
    $_SESSION['glpiID'] = $id;
    $_SESSION['glpiname'] = $admin->fields['name'];
    $_SESSION['glpi_use_mode'] = Session::NORMAL_MODE;
    $_SESSION['glpi_currenttime'] = date('Y-m-d H:i:s');
    $_SESSION['glpidefault_entity'] = 0;
    $admin->loadPreferencesInSession();
    Session::initEntityProfiles($id);
    Session::changeProfile(4);
}

function custom_glpi_upsert(string $type, array $criteria, array $values): int
{
    $item = new $type();
    if ($item->getFromDBByCrit($criteria)) {
        $id = (int) $item->getID();
        if (!$item->update(['id' => $id] + $values)) {
            throw new CustomGlpiError('Native update failed for ' . $type);
        }
    } else {
        $id = (int) $item->add($values);
        if ($id <= 0) {
            throw new CustomGlpiError('Native creation failed for ' . $type);
        }
    }
    return $id;
}

function custom_glpi_write(string $path, array $value): void
{
    $encoded = json_encode($value, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR) . "\n";
    if (file_put_contents($path, $encoded, LOCK_EX) === false) {
        throw new CustomGlpiError('Cannot write public evidence');
    }
    chmod($path, 0644);
    echo json_encode(['status' => $value['status'], 'evidence' => $path], JSON_THROW_ON_ERROR) . "\n";
}

function custom_glpi_fail(Throwable $error): never
{
    $reason = $error instanceof CustomGlpiError ? $error->getMessage() : get_class($error);
    fwrite(STDERR, 'GLPI command failed: ' . $reason . "\n");
    exit(1);
}
