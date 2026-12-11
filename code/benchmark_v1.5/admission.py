"""Admission policy for audited human references."""

DEFAULT_MIN_HUMAN_ROUT = 95.0


def admission_policy(rules):
    adm = rules.get('admission', {})
    minimum = adm.get('min_human_rout_percent', DEFAULT_MIN_HUMAN_ROUT)
    if type(minimum) not in (int, float) or not 0 <= minimum <= 100:
        raise ValueError('min_human_rout_percent must be between 0 and 100')
    out = dict(min_human_rout_percent=minimum, quarantine_native_disconnected_high_speed_nets=True)
    for key in ('quarantine_human_electrical_shorts', 'quarantine_human_severe_drc',
                'quarantine_legacy_pro_rules', 'tier2_silver_max_human_copper_drv'):
        if key in adm:
            out[key] = adm[key]
    return out


def admission_evidence(blocked, rout, disconnected=(), *, policy=None,
                       human_shorting_items=None, human_copper_drv=None, rules_source=None):
    minimum = DEFAULT_MIN_HUMAN_ROUT if policy is None else policy['min_human_rout_percent']
    nets = sorted(set(disconnected))
    reasons = []
    if blocked:
        reasons.append('native_fixed_copper_short')
    if rout is not None and rout < minimum:
        reasons.append('human_rout_lt_95' if minimum == 95 else 'human_rout_below_minimum')
    if nets:
        reasons.append('native_disconnected_high_speed_nets')
    if policy and policy.get('quarantine_human_electrical_shorts') and (human_shorting_items or 0) > 0:
        reasons.append('human_reference_electrical_shorts')
    max_silver = policy.get('tier2_silver_max_human_copper_drv') if policy else None
    if policy and policy.get('quarantine_human_severe_drc') and max_silver is not None and (human_copper_drv or 0) > max_silver:
        reasons.append('human_reference_severe_drc')
    if policy and policy.get('quarantine_legacy_pro_rules') and rules_source == 'legacy_pro':
        reasons.append('legacy_pro_missing_native_kicad_pro_rules')
    ev = dict(reasons=reasons, human_rout=rout, min_human_rout_percent=minimum,
              native_disconnected_high_speed_nets=nets, native_disconnected_high_speed_net_count=len(nets))
    if human_shorting_items is not None:
        ev['human_shorting_items'] = int(human_shorting_items)
    if human_copper_drv is not None:
        ev['human_copper_drv'] = int(human_copper_drv)
    if rules_source is not None:
        ev['rules_source'] = rules_source
    return ev


def high_speed_paths(spec, initial):
    paths = {path: item['net'] for rule in spec['rules'] if rule['metric'] in ('XT-L', 'BOL')
             for path, item in rule.get('paths', {}).items()}
    # A single high-speed net can have physical rules without a coupling group.
    unmapped = {rule['path'] for rule in spec['rules'] if rule['metric'] in ('SPC', 'Ref-Max', 'RVR', 'SCV')
                and 'path' in rule} - paths.keys()
    if unmapped:
        import pcbnew as k

        board = k.LoadBoard(str(initial))
        if board is None:
            raise ValueError(f'cannot identify high-speed path nets in {initial}')
        pin_nets = {}
        for fp in board.GetFootprints():
            for pad in fp.Pads():
                pin = f'{fp.GetReference()}.{pad.GetNumber()}'
                pin_nets.setdefault(pin, set()).add(pad.GetNetname())
        for path in unmapped:
            a, b = spec['paths'][path]
            shared = (pin_nets.get(a, set()) & pin_nets.get(b, set())) - {''}
            if len(shared) != 1:
                raise ValueError(f'{spec["id"]}: cannot identify the net for high-speed path {path}')
            paths[path], = shared
    return paths


def disconnected_high_speed(spec, run, initial):
    """Return scoped nets with multiple pad groups in KiCad's filled human board."""
    groups = run['groups']['final']
    disconnected = {net: count for net, count in groups.items() if count > 1}
    if not disconnected:
        return {}
    missing = spec.get('auto_detection', {}).get('missing', {}).get('high_speed_path', [])
    targets = set(missing) | set(high_speed_paths(spec, initial).values())
    targets.update(rule['net'] for rule in spec['rules'] if rule['metric'] == 'V-Stub' and 'net' in rule)
    return {net: disconnected[net] for net in sorted(targets & disconnected.keys())}
