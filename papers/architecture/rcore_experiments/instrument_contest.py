"""Install the contest measurements into an isolated rCore checkout."""
from pathlib import Path


def inject(path, anchor, addition, old_entry, new_entry):
    path = Path(path)
    source = path.read_text(encoding="utf-8")
    assert source.count(anchor) == source.count(old_entry) == 1
    source = source.replace(anchor, addition + "\n" + anchor)
    path.write_text(source.replace(old_entry, new_entry), encoding="utf-8")


Path("user/src/bin/context_read_bench.rs").write_text(r'''#![no_std]
#![no_main]

use user_lib::{AgentInfo, AgentType, ContextNode, ContextPathInfo, context_clear, context_push,
    context_query, get_time, println, sys_agent_create, sys_agent_domain_info,
    sys_agent_domain_release, sys_agent_info, waitpid, AgentDomainInfo};

#[inline(never)]
fn node(sequence: u64) -> ContextNode {
    context_query(Some(sequence)).unwrap().matched_node().unwrap().unwrap()
}

#[inline(never)]
fn direct(info: &ContextPathInfo, slot: u32) -> ContextNode {
    let address = info.base as usize + slot as usize * core::mem::size_of::<ContextNode>();
    unsafe { (address as *const ContextNode).read_volatile() }
}

fn checksum(record: &ContextNode) -> u64 {
    record.sequence ^ u64::from(record.flags) ^ u64::from(record.request[0])
        ^ u64::from(record.result[1])
}

#[inline(never)]
fn measure(method: usize, nodes: usize, first_seq: u64, passes: usize) -> u64 {
    let mut sum = 0u64;
    for _ in 0..passes {
        match method {
            0 => {
                for i in 0..nodes {
                    sum = sum.wrapping_add(checksum(&node(first_seq + i as u64)));
                }
            }
            1 => {
                for item in context_query(None).unwrap().iter() {
                    sum = sum.wrapping_add(checksum(&item.unwrap()));
                }
            }
            _ => {
                let path = context_query(None).unwrap();
                let info = path.info();
                for i in 0..nodes {
                    sum = sum.wrapping_add(checksum(&direct(info, (info.head + i as u32) % info.capacity)));
                }
            }
        }
    }
    sum
}

#[inline(never)]
fn path_read_bench() {
    const READS: usize = 32768;
    for nodes in [8usize, 32, 64, 128] {
        context_clear().unwrap();
        for i in 0..nodes {
            context_push(&[i as u8, 0x51], &[0x73, i as u8], i as u32).unwrap();
        }
        let snapshot = context_query(None).unwrap();
        let meta = snapshot.info();
        assert_eq!(meta.count as usize, nodes);
        let first_seq = meta.next_sequence - nodes as u64;
        for (i, item) in snapshot.iter().enumerate() {
            let slot = (meta.head + i as u32) % meta.capacity;
            assert_eq!(item.unwrap(), direct(meta, slot));
            assert_eq!(node(first_seq + i as u64), direct(meta, slot));
        }
        let mut expected = None;
        for trial in 0..6 {
            for offset in 0..3 {
                let method = (trial + offset) % 3;
                let start = get_time();
                let sum = measure(method, nodes, first_seq, READS / nodes);
                let elapsed = get_time() - start;
                assert_eq!(*expected.get_or_insert(sum), sum);
                assert_eq!(context_query(None).unwrap().info().version, meta.version);
                println!("PATH_BENCH nodes={} trial={} method={} reads={} elapsed_ms={} checksum={}",
                    nodes, trial, method, READS, elapsed, sum);
            }
        }
    }
}

#[unsafe(no_mangle)]
fn main() -> i32 {
    let mut info = AgentInfo::default();
    if sys_agent_info(0, &mut info) == 0 {
        assert_eq!(info.context_pages, 16);
        path_read_bench();
        return 0;
    }
    let pid = sys_agent_create("context_read_bench", AgentType::Worker, 16);
    assert!(pid > 0);
    let mut domain = AgentDomainInfo::default();
    assert_eq!(sys_agent_domain_info(pid as usize, &mut domain), 0);
    let mut code = -99;
    assert_eq!(waitpid(pid as usize, &mut code), pid);
    assert_eq!(code, 0);
    assert_eq!(sys_agent_domain_release(domain.domain_id), 0);
    println!("PATH_BENCH_PASS exit=0 domain_release=0");
    0
}
''', encoding="utf-8")


inject("user/src/bin/agent_scenario.rs", "fn knowledge(a: &mut Agent)", r'''
fn contest_admin(a: &mut Agent) -> Outcome<()> {
    let principal = a.peer(0)?;
    events::watch(event_mask(MESSAGE_RECEIVED))?;
    let target = a.create("contest_scheduler", b"status", b"contest-admin", b"scheduler=ready")?;
    let report = a.create("contest_report", b"report", b"contest-admin", b"00:pending_")?;
    let other = a.create("contest_unrelated", b"status", b"other", b"scheduler=alert")?;
    let pid = checked(fork())?;
    if pid == 0 {
        events::watch(event_mask(HEARTBEAT) | event_mask(MESSAGE_RECEIVED))?;
        events::watch_file(target as usize)?;
        a.send(principal, 31, b"armed")?;
        let mut version = 0;
        let mut previous_decision = 0;
        for _ in 0..3 {
            for event_kind in [FILE_CHANGED, HEARTBEAT] {
                if event_kind == HEARTBEAT { events::heartbeat_set(100)?; }
                let event = loop {
                    let event = events::wait()?;
                    if event.kind != MESSAGE_RECEIVED { break event; }
                };
                assert_eq!(event.kind, event_kind);
                assert_eq!(event.dropped, 0);
                if event_kind == FILE_CHANGED { assert_eq!(event.source, target); }
                if event_kind == HEARTBEAT { events::heartbeat_stop()?; }
                version += 1;
                if previous_decision != 0 {
                    let previous = context_query(Some(previous_decision))?.matched_node()?.ok_or(-2isize)?;
                    let report_before_update = a.call(FS_READ, &[Number(report), Number(0), Number(32)])?;
                    assert_eq!(report_before_update, &previous.result[..previous.result_len as usize]);
                }
                let start_seq = context_query(None)?.info().next_sequence;
                a.call(GET_SYSTEM_STATUS, &[])?;
                let mut filters = Vec::new();
                filter(&mut filters, FS_TYPE, b"status");
                filter(&mut filters, FS_TAGS, b"contest-admin");
                filter(&mut filters, FS_KEYWORD, b"scheduler=");
                let found = a.lookup(&filters)?;
                assert_eq!(found, target);
                let payload = a.call(FS_READ, &[Number(found), Number(0), Number(32)])?;
                let status = match payload {
                    b"scheduler=alert" => "escalate",
                    b"scheduler=ready" => "healthy_",
                    _ => return Err(-22),
                };
                let body = format!("{version:02}:{status}");
                a.call(FS_WRITE, &[Number(report), Number(0), Bytes(body.as_bytes())])?;
                let decision = context_push(b"scheduler patrol decision", body.as_bytes(), event_kind)?;
                assert_eq!(decision, start_seq + 4);
                for (i, id) in [GET_SYSTEM_STATUS, QUERY_FILE, FS_READ, FS_WRITE].into_iter().enumerate() {
                    let node = context_query(Some(start_seq + i as u64))?.matched_node()?.ok_or(-2isize)?;
                    assert_eq!(node.reserved, TOOL_CONTEXT_MARKER);
                    assert_eq!(le_u32(&node.request, 8), Some(id));
                }
                let node = context_query(Some(decision))?.matched_node()?.ok_or(-2isize)?;
                assert_eq!(&node.result[..node.result_len as usize], body.as_bytes());
                user_lib::print!("{}", format!("ADMIN_TRACE phase={version} event={event_kind} source={found} report={report} start_seq={start_seq} previous_seq={previous_decision} decision_seq={decision} payload={body}\n"));
                previous_decision = decision;
                a.send(principal, 32, body.as_bytes())?;
                assert_eq!(a.receive(33, Some(principal))?, [version]);
            }
        }
        return Ok(());
    }
    let monitor = a.peer(pid)?;
    a.receive(31, Some(monitor))?;
    let mut version = 0;
    for status in ["alert", "ready", "alert"] {
        let noise = b"scheduler=ready";
        a.call(FS_WRITE, &[Number(other), Number(0), Bytes(noise)])?;
        let payload = format!("scheduler={status}");
        a.call(FS_WRITE, &[Number(target), Number(0), Bytes(payload.as_bytes())])?;
        for _ in 0..2 {
            version += 1;
            let body = a.receive(32, Some(monitor))?;
            let outcome = if status == "alert" { "escalate" } else { "healthy_" };
            let expected = format!("{version:02}:{outcome}");
            assert_eq!(body, expected.as_bytes());
            assert_eq!(a.call(FS_READ, &[Number(report), Number(0), Number(32)])?, body);
            a.send(monitor, 33, &[version])?;
        }
    }
    reap(monitor)?;
    println!("ADMIN_PASS verified=6 file_wakeups=3 heartbeat_wakeups=3");
    Ok(())
}

''', "        monitor(&mut agent)", "        contest_admin(&mut agent)")
