"""Add independent Capability and IPC probes to an isolated rCore checkout."""
from pathlib import Path


path = Path("user/src/bin/agent_scenario.rs")
source = path.read_text(encoding="utf-8")
probe = r'''
const PROBE_BODY: &[u8] = b"scheduler ready";
const OWNER_READS: usize = 256;

fn probe_read(a: &mut Agent, handle: u64, file: u64, expected: &[u8]) -> Outcome<isize> {
    let reply = tool::call(FS_READ, handle, &[Number(file), Number(0), Number(32)], &mut a.output)?;
    if reply.error == 0 {
        assert_eq!(reply.data, expected);
    }
    Ok(reply.error as isize)
}

fn probe_read_batch(a: &mut Agent, handle: u64) -> Outcome<isize> {
    let start = get_time();
    for _ in 0..OWNER_READS {
        assert_eq!(probe_read(a, handle, 1, PROBE_BODY)?, 0);
    }
    Ok(get_time() - start)
}

fn capability_owner(a: &mut Agent) -> Outcome<()> {
    let file = a.create("scope_primary", b"status", b"cap-probe", PROBE_BODY)?;
    let other = a.create("scope_secondary", b"status", b"cap-probe", b"separate record")?;
    // The test image starts with an empty protected-file catalog. Check the fixed fixture IDs
    // that the separate Worker executable uses for its pre-grant reads.
    assert_eq!((file, other), (1, 2));
    for trial in 0..12 {
        let revoke = trial % 2 == 0;
        let owner_first = trial % 4 < 2;
        let mut owner_ms = 0;
        if owner_first { owner_ms = probe_read_batch(a, 0)?; }
        let pid = checked(sys_agent_create("agent_scenario", AgentType::Worker, 0))?;
        let peer = a.peer(pid)?;
        let mut worker_domain = AgentDomainInfo::default();
        let mut owner_domain = AgentDomainInfo::default();
        checked(sys_agent_domain_info(pid as usize, &mut worker_domain))?;
        checked(sys_agent_domain_info(0, &mut owner_domain))?;
        assert_ne!(worker_domain.domain_id, owner_domain.domain_id);
        sleep(100);
        let lease_ms = if revoke { 5000 } else { 1300 };
        let handle = field(a.call(FS_GRANT, &[Number(file), Number(pid), Number(peer.instance),
            Number(FILE_READ), Number(lease_ms)])?, 0)?;
        let action_ms = if revoke {
            sleep(450);
            checked(capability_call(CapabilityOp::Revoke,
                &CapabilityRequest { handle, ..CapabilityRequest::default() }))?;
            get_time()
        } else { 0 };
        reap(peer)?;
        checked(sys_agent_domain_release(worker_domain.domain_id))?;
        if !owner_first { owner_ms = probe_read_batch(a, 0)?; }
        assert_eq!(probe_read(a, 0, file, PROBE_BODY)?, 0);
        assert_eq!(probe_read(a, 0, other, b"separate record")?, 0);
        user_lib::print!("{}", format!("CAP_OWNER trial={trial} revoke={} handle={handle} owner_ms={owner_ms} reads={OWNER_READS} lease_ms={lease_ms} action_ms={action_ms} domain={} unchanged=1\n", u8::from(revoke), worker_domain.domain_id));
    }
    println!("CAP_MATRIX_PASS trials=12");
    Ok(())
}

fn capability_worker(a: &mut Agent) -> Outcome<()> {
    assert_eq!(capability_call(CapabilityOp::Next, &CapabilityRequest::default()), -2);
    let before = probe_read(a, 0, 1, PROBE_BODY)?;
    assert_eq!(before, -13);
    let deadline = get_time() + 2000;
    let handle = loop {
        let result = capability_call(CapabilityOp::Next, &CapabilityRequest::default());
        if result > 0 { break result as u64; }
        assert_eq!(result, -2);
        assert!(get_time() < deadline);
        sleep(5);
    };
    let mut info = CapabilityInfo::default();
    checked(capability_call(CapabilityOp::Info, &CapabilityRequest {
        handle, output: (&raw mut info) as u64, ..CapabilityRequest::default()
    }))?;
    assert_eq!((info.resource_id, info.rights), (1, FILE_READ));
    let live = probe_read(a, handle, 1, PROBE_BODY)?;
    let no_handle = probe_read(a, 0, 1, PROBE_BODY)?;
    let wrong_file = probe_read(a, handle, 2, b"separate record")?;
    let write = tool::call(FS_WRITE, handle, &[Number(1), Number(0), Bytes(b"unexpected")], &mut a.output)?.error;
    assert_eq!((live, no_handle, wrong_file, write), (0, -13, -13, -13));
    let granted_ms = probe_read_batch(a, handle)?;
    let deadline = get_time() + 4000;
    let (terminal, observed_ms) = loop {
        let code = probe_read(a, handle, 1, PROBE_BODY)?;
        if code != 0 { break (code, get_time()); }
        assert!(get_time() < deadline);
        sleep(10);
    };
    assert!(matches!(terminal, -125 | -110));
    let expires = info.lease_expiry_ms;
    user_lib::print!("{}", format!("CAP_WORKER handle={handle} before={before} live={live} no_handle={no_handle} wrong_file={wrong_file} write={write} terminal={terminal} expires={expires} observed_ms={observed_ms} granted_ms={granted_ms} reads={OWNER_READS}\n"));
    Ok(())
}

const IPC_PULSES: usize = 3;

fn ipc_worker(a: &mut Agent, principal: Peer, id: usize, method: usize, key: &str) -> Outcome<()> {
    let mut samples = Vec::new();
    if method == 2 { events::watch(event_mask(MESSAGE_RECEIVED))?; }
    let initial = field(a.call(GET_RESOURCE_USAGE, &[])?, 48)?;
    a.send(principal, 80, &[id as u8])?;
    for pulse in 1..=IPC_PULSES {
        let mut empty = 0;
        let mut dropped = 0;
        let payload = loop {
            if method == 2 {
                let event = events::wait()?;
                assert_eq!(event.kind, MESSAGE_RECEIVED);
                dropped += event.dropped;
            } else {
                sleep(if method == 0 { 10 } else { 50 });
            }
            match a.call(RECEIVE_MESSAGE, &[]) {
                Ok(message) => {
                    assert_eq!(field(message, 32)?, 81);
                    assert_eq!((field(message, 8)?, field(message, 56)?), (principal.pid, principal.instance));
                    break message.get(MESSAGE_HEADER..).ok_or(-5isize)?;
                }
                Err(-11) => empty += 1,
                Err(error) => return Err(error),
            }
        };
        assert_eq!(payload, [id as u8, pulse as u8]);
        samples.push((get_time(), empty, dropped));
        a.send(principal, 82, &[id as u8, pulse as u8])?;
    }
    let dispatches = field(a.call(GET_RESOURCE_USAGE, &[])?, 48)? - initial;
    sleep(300);
    for (i, (received, empty, dropped)) in samples.into_iter().enumerate() {
        let pulse = i + 1;
        user_lib::print!("{}", format!("IPC_RX {key} worker={id} pulse={pulse} received={received} empty={empty} dropped={dropped}\n"));
    }
    user_lib::print!("{}", format!("IPC_AGENT {key} worker={id} dispatches={dispatches}\n"));
    Ok(())
}

fn ipc_benchmark(a: &mut Agent) -> Outcome<()> {
    let principal = a.peer(0)?;
    events::watch(event_mask(MESSAGE_RECEIVED))?;
    for n in [1usize, 4, 8, 16] {
        for trial in 0..6 {
            for order in 0..3 {
                let method = (order + trial) % 3;
                let key = format!("n={n} trial={trial} method={method}");
                let mut peers = Vec::new();
                for id in 0..n {
                    let pid = checked(fork())?;
                    if pid == 0 {
                        let result = ipc_worker(a, principal, id, method, &key);
                        if let Err(error) = result { println!("IPC worker failed: {} ({})", error, key); }
                        user_lib::exit(i32::from(result.is_err()));
                    }
                    peers.push(a.peer(pid)?);
                    assert_eq!(a.receive(80, Some(peers[id]))?, [id as u8]);
                }
                for pulse in 1..=IPC_PULSES {
                    sleep(200 + (trial * 17 + pulse * 7) % 47);
                    let mut tx = Vec::new();
                    for (id, &peer) in peers.iter().enumerate() {
                        tx.push(get_time());
                        a.send(peer, 81, &[id as u8, pulse as u8])?;
                    }
                    let mut seen = vec![false; n];
                    for _ in 0..n {
                        let ack = a.receive(82, None)?;
                        let id = ack[0] as usize;
                        assert_eq!(ack, [id as u8, pulse as u8]);
                        assert!(!seen[id]);
                        seen[id] = true;
                    }
                    for (id, sent) in tx.into_iter().enumerate() {
                        user_lib::print!("{}", format!("IPC_TX {key} worker={id} pulse={pulse} sent={sent}\n"));
                    }
                }
                for peer in peers { reap(peer)?; }
                user_lib::print!("{}", format!("IPC_ROUND {key} verified={}\n", n * IPC_PULSES));
            }
        }
    }
    println!("IPC_MATRIX_PASS rounds=72");
    Ok(())
}

'''
anchor = "fn benchmark(a: &mut Agent)"
assert source.count(anchor) == 1
source = source.replace(anchor, probe + anchor)
for old, new in (("monitor", "ipc_benchmark"), ("lease_test", "capability_owner"),
                 ("lease_worker", "capability_worker")):
    entry = f"        {old}(&mut agent)"
    assert source.count(entry) == 1
    source = source.replace(entry, f"        {new}(&mut agent)")
path.write_text(source, encoding="utf-8")
