<?php
declare(strict_types=1);
require '/opt/custom-glpi/common.php';

function seed_operator_session(int $id): void
{
    $user = new User();
    if (!$user->getFromDB($id)) {
        throw new CustomGlpiError('Task operator is missing');
    }
    $_SESSION['glpiID'] = $id;
    $_SESSION['glpiname'] = $user->fields['name'];
    $_SESSION['glpi_use_mode'] = Session::NORMAL_MODE;
    $_SESSION['glpi_currenttime'] = date('Y-m-d H:i:s');
    $_SESSION['glpidefault_entity'] = 0;
    $user->loadPreferencesInSession();
    Session::initEntityProfiles($id);
    Session::changeProfile(6);
}

function seed_read_state(array $objects, array $users): array
{
    global $DB;
    $names = [];
    foreach ($users as $name => $user) {
        $names[(int) $user['id']] = $name;
    }
    seed_operator_session((int) $users['blake']['id']);
    $states = [];
    foreach ($objects as $key => $object) {
        if ($object['kind'] === 'ticket') {
            $item = new Ticket();
            if (!$item->getFromDB((int) $object['id']) || !$item->can((int) $object['id'], READ)) {
                throw new CustomGlpiError('Task operator cannot read a declared ticket');
            }
            $assignees = [];
            foreach ($item->getUsers(CommonITILActor::ASSIGN) as $actor) {
                if (!isset($names[(int) $actor['users_id']])) {
                    throw new CustomGlpiError('Ticket contains a user outside the public mapping');
                }
                $assignees[] = $names[(int) $actor['users_id']];
            }
            $states[$key] = [
                'status' => (int) $item->fields['status'],
                'global_validation' => (int) $item->fields['global_validation'],
                'assignees' => $assignees,
                'time_to_resolve' => $item->fields['time_to_resolve'],
                'solutions_count' => (int) countElementsInTable('glpi_itilsolutions', ['itemtype' => 'Ticket', 'items_id' => (int) $object['id']]),
            ];
        } elseif ($object['kind'] === 'validation') {
            $item = new TicketValidation();
            if (!$item->getFromDB((int) $object['id']) || !$item->can((int) $object['id'], READ)) {
                throw new CustomGlpiError('Task operator cannot read a declared approval');
            }
            $states[$key] = ['status' => (int) $item->fields['status'], 'approver' => $names[(int) $item->fields['users_id_validate']], 'comment_empty' => trim((string) $item->fields['comment_validation']) === ''];
        } else {
            throw new CustomGlpiError('Unsupported task object kind');
        }
    }
    return $states;
}

try {
    $options = getopt('', ['mode:', 'input:', 'output:']);
    if (!isset($options['mode'], $options['input'], $options['output']) || !in_array($options['mode'], ['apply', 'read'], true)) {
        throw new CustomGlpiError('Task import requires --mode apply|read --input PATH --output PATH');
    }
    if ((fileperms($options['input']) & 0077) !== 0) {
        throw new CustomGlpiError('Task input must be mode 0600 or stricter');
    }
    $input = json_decode(file_get_contents($options['input']), true, 512, JSON_THROW_ON_ERROR);
    if (!in_array($input['purpose'], ['task', 'acceptance'], true)) {
        throw new CustomGlpiError('Task purpose must be task or acceptance');
    }
    custom_glpi_include();
    $inventory = custom_glpi_inventory();
    foreach (CUSTOM_GLPI_NAMES as $name) {
        if ((int) $input['users'][$name]['id'] !== (int) $inventory['users'][$name]['id']) {
            throw new CustomGlpiError('Task user mapping differs from the initialized public baseline');
        }
    }
    $users = $inventory['users'];
    $objects = $input['objects'] ?? [];
    if ($options['mode'] === 'apply') {
        if (custom_glpi_seed_has_objects($inventory['task_data_counts'])) {
            throw new CustomGlpiError('Task import requires a fresh seed-free public baseline');
        }
        custom_glpi_admin_session((int) $users['alex']['id']);
        foreach ($input['tickets'] as $data) {
            $category = new ITILCategory();
            if (!$category->getFromDBByCrit(['name' => $data['category'], 'entities_id' => 0])) {
                throw new CustomGlpiError('A declared ticket category is missing');
            }
            $ticket = new Ticket();
            $values = [
                'name' => $data['name'], 'content' => $data['content'],
                'entities_id' => 0, 'type' => Ticket::DEMAND_TYPE,
                'status' => (int) ($data['status'] ?? CommonITILObject::ASSIGNED),
                'itilcategories_id' => $category->getID(),
                '_users_id_requester' => (int) $users[$data['requester']]['id'],
                '_users_id_assign' => (int) $users[$data['assignee']]['id'],
                '_disablenotif' => true,
            ];
            if (isset($data['time_to_resolve'])) {
                $values['time_to_resolve'] = $data['time_to_resolve'];
            }
            $id = (int) $ticket->add($values);
            if ($id <= 0) {
                throw new CustomGlpiError('Native task ticket creation failed');
            }
            $objects[$data['key']] = ['id' => $id, 'kind' => 'ticket', 'url' => 'http://glpi.test/front/ticket.form.php?id=' . $id];
        }
        foreach ($input['validations'] ?? [] as $data) {
            if (!isset($objects[$data['ticket']]) || $objects[$data['ticket']]['kind'] !== 'ticket') {
                throw new CustomGlpiError('Approval references an undeclared ticket');
            }
            if ($data['approver'] !== 'blake') {
                throw new CustomGlpiError('This release prelogs Blake; task approval must be assigned to Blake');
            }
            $validation = new TicketValidation();
            $id = (int) $validation->add(['tickets_id' => $objects[$data['ticket']]['id'], 'users_id_validate' => (int) $users[$data['approver']]['id'], 'entities_id' => 0, 'comment_submission' => $data['comment'] ?? '', '_disablenotif' => true]);
            if ($id <= 0 || !$validation->getFromDB($id) || (int) $validation->fields['status'] !== CommonITILValidation::WAITING) {
                throw new CustomGlpiError('Native task approval did not begin in WAITING state');
            }
            $objects[$data['key']] = ['id' => $id, 'kind' => 'validation', 'ticket_ref' => $data['ticket']];
        }
    }
    $states = seed_read_state($objects, $users);
    custom_glpi_write($options['output'], ['status' => $options['mode'] === 'apply' ? 'task_initialized' : 'task_state_read', 'purpose' => $input['purpose'], 'objects' => $objects, 'states' => $states, 'read_only' => $options['mode'] === 'read']);
} catch (Throwable $error) {
    custom_glpi_fail($error);
}

function custom_glpi_seed_has_objects(array $counts): bool
{
    foreach ($counts as $count) {
        if ((int) $count !== 0) {
            return true;
        }
    }
    return false;
}
