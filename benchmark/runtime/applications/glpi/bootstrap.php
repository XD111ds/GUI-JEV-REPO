<?php
declare(strict_types=1);
require __DIR__ . '/common.php';

try {
    $options = custom_glpi_options(true);
    $private = custom_glpi_private($options['private']);
    custom_glpi_include();
    global $DB;
    foreach (['glpi_tickets', 'glpi_changes', 'glpi_problems'] as $table) {
        if ((int) countElementsInTable($table) !== 0) {
            throw new CustomGlpiError('Bootstrap refuses a database containing task business objects');
        }
    }
    $admin = new User();
    if (!$admin->getFromDBByCrit(['name' => 'alex']) && !$admin->getFromDBByCrit(['name' => 'glpi'])) {
        throw new CustomGlpiError('No existing bootstrap administrator');
    }
    custom_glpi_admin_session((int) $admin->getID());
    Config::setConfigurationValues('core', ['language' => 'en_GB', 'timezone' => 'Asia/Hong_Kong', 'url_base' => $private['origin'], 'use_notifications' => '0', 'enable_api' => '0']);
    Telemetry::disable();

    $tech = ProfileRight::getProfileRights(6);
    ProfileRight::updateProfileRights(6, ['ticket' => (int) $tech['ticket'] | READ | UPDATE | CREATE | Ticket::READALL | Ticket::ASSIGN | Ticket::OWN, 'ticketvalidation' => TicketValidation::CREATEREQUEST | TicketValidation::CREATEINCIDENT | TicketValidation::VALIDATEREQUEST | TicketValidation::VALIDATEINCIDENT, 'solutiontemplate' => READ, 'itilcategory' => READ]);
    $userIds = [];
    foreach (CUSTOM_GLPI_NAMES as $name) {
        $password = $private['users'][$name]['password'];
        $profile = $name === 'alex' ? 4 : 6;
        $values = ['name' => $name, 'realname' => ucfirst($name), 'firstname' => '', 'password' => $password, 'password2' => $password, 'authtype' => Auth::DB_GLPI, 'auths_id' => 0, 'is_active' => 1, 'is_deleted' => 0, 'language' => 'en_GB', 'timezone' => 'Asia/Hong_Kong', 'entities_id' => 0, '_profiles_id' => $profile, '_entities_id' => 0, '_is_recursive' => 1];
        $id = custom_glpi_upsert('User', ['name' => $name, 'authtype' => Auth::DB_GLPI, 'auths_id' => 0], $values);
        $authorization = new Profile_User();
        foreach ($DB->request(['FROM' => 'glpi_profiles_users', 'WHERE' => ['users_id' => $id]]) as $row) {
            if ((int) $row['profiles_id'] !== $profile && !$authorization->delete(['id' => $row['id']], true)) {
                throw new CustomGlpiError('Cannot remove an extra user authorization');
            }
        }
        custom_glpi_upsert('Profile_User', ['users_id' => $id, 'profiles_id' => $profile, 'entities_id' => 0], ['users_id' => $id, 'profiles_id' => $profile, 'entities_id' => 0, 'is_recursive' => 1, 'is_dynamic' => 0]);
        $user = new User();
        if (!$user->update(['id' => $id, 'profiles_id' => $profile]) || !$user->getFromDB($id) || !password_verify($password, $user->fields['password'])) {
            throw new CustomGlpiError('Native user creation/default profile/password verification failed');
        }
        $userIds[$name] = $id;
    }
    custom_glpi_admin_session($userIds['alex']);
    $user = new User();
    $authorization = new Profile_User();
    foreach ($DB->request(['SELECT' => ['id', 'name'], 'FROM' => 'glpi_users']) as $row) {
        if (in_array($row['name'], CUSTOM_GLPI_NAMES, true)) {
            continue;
        }
        if (!$user->update(['id' => $row['id'], 'is_active' => 0])) {
            throw new CustomGlpiError('Cannot disable a stock user');
        }
        foreach ($DB->request(['FROM' => 'glpi_profiles_users', 'WHERE' => ['users_id' => $row['id']]]) as $right) {
            if (!$authorization->delete(['id' => $right['id']], true)) {
                throw new CustomGlpiError('Cannot withdraw a stock user authorization');
            }
        }
    }

    $templateId = custom_glpi_upsert('TicketTemplate', ['name' => 'Task Baseline', 'entities_id' => 0], ['name' => 'Task Baseline', 'entities_id' => 0, 'is_recursive' => 1]);
    $entity = new Entity();
    if (!$entity->update(['id' => 0, 'name' => 'Task Workspace', 'auto_assign_mode' => Entity::CONFIG_NEVER, 'autoclose_delay' => Entity::CONFIG_NEVER, 'autopurge_delay' => Entity::CONFIG_NEVER, 'notclosed_delay' => Entity::CONFIG_NEVER, 'inquest_rate' => 0, 'inquest_delay' => Entity::CONFIG_NEVER, 'tickettemplates_id' => $templateId])) {
        throw new CustomGlpiError('Cannot configure the public entity');
    }
    foreach (['Service Desk', 'Escalations'] as $groupName) {
        $groupId = custom_glpi_upsert('Group', ['name' => $groupName, 'entities_id' => 0], ['name' => $groupName, 'entities_id' => 0, 'is_recursive' => 1, 'is_assign' => 1, 'is_requester' => 1, 'is_notify' => 0, 'is_task' => 1, 'is_usergroup' => 1]);
        foreach ($userIds as $name => $id) {
            if ($groupName === 'Escalations' && !in_array($name, ['alex', 'blake', 'harper'], true)) {
                continue;
            }
            custom_glpi_upsert('Group_User', ['groups_id' => $groupId, 'users_id' => $id], ['groups_id' => $groupId, 'users_id' => $id, 'is_dynamic' => 0, 'is_manager' => $name === 'alex' ? 1 : 0]);
        }
        if ($groupName === 'Service Desk') {
            $deskId = $groupId;
        }
    }
    foreach (['Access', 'Hardware', 'Software'] as $name) {
        custom_glpi_upsert('ITILCategory', ['name' => $name, 'entities_id' => 0], ['name' => $name, 'entities_id' => 0, 'is_recursive' => 1, 'is_helpdeskvisible' => 1, 'is_incident' => 1, 'is_request' => 1, 'groups_id' => $deskId, 'tickettemplates_id_incident' => $templateId, 'tickettemplates_id_demand' => $templateId]);
    }
    $solutionType = custom_glpi_upsert('SolutionType', ['name' => 'Resolved', 'entities_id' => 0], ['name' => 'Resolved', 'entities_id' => 0, 'is_recursive' => 1]);
    custom_glpi_upsert('SolutionTemplate', ['name' => 'Standard Resolution', 'entities_id' => 0], ['name' => 'Standard Resolution', 'entities_id' => 0, 'is_recursive' => 1, 'solutiontypes_id' => $solutionType, 'content' => '<p>Completed using the approved procedure.</p>']);

    foreach ($DB->request(['FROM' => 'glpi_rules', 'WHERE' => ['sub_type' => ['RuleTicket', 'RuleMailCollector']]]) as $row) {
        $ruleType = $row['sub_type'];
        $rule = new $ruleType();
        if (!$rule->update(['id' => $row['id'], 'is_active' => 0])) {
            throw new CustomGlpiError('Cannot disable a ticket/mail rule');
        }
    }
    foreach ($DB->request(['FROM' => 'glpi_crontasks']) as $row) {
        if (custom_glpi_business_cron($row)) {
            $task = new CronTask();
            if (!$task->update(['id' => $row['id'], 'state' => CronTask::STATE_DISABLE])) {
                throw new CustomGlpiError('Cannot disable a business automatic action');
            }
        }
    }
    $inventory = custom_glpi_inventory();
    custom_glpi_write($options['output'], ['status' => 'public_baseline_initialized', 'credentials_logged' => false] + $inventory);
} catch (Throwable $error) {
    custom_glpi_fail($error);
}
