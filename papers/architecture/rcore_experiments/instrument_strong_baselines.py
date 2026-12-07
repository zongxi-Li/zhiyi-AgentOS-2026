"""Prepare an isolated Guest with calibrated Capability and blocking IPC baselines."""
from pathlib import Path
from runpy import run_path


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one occurrence of {old!r}")
    return text.replace(old, new)


run_path(str(Path(__file__).with_name("instrument_isolation_ipc.py")))
path = Path("user/src/bin/agent_scenario.rs")
source = path.read_text(encoding="utf-8")
source = replace(source, '    println!("CAP_MATRIX_PASS trials=12");', r'''
    let subject = a.peer(0)?;
    let own_handle = field(a.call(FS_GRANT, &[Number(file), Number(subject.pid), Number(subject.instance),
        Number(FILE_READ), Number(20000)])?, 0)?;
    for trial in 0..12 {
        let mut samples = [0, 0];
        for turn in 0..2 {
            let method = (trial + turn) % 2;
            let handle = if method == 0 { 0 } else { own_handle };
            assert_eq!(probe_read(a, handle, file, PROBE_BODY)?, 0);
            let start = get_time();
            for _ in 0..1024 {
                assert_eq!(probe_read(a, handle, file, PROBE_BODY)?, 0);
            }
            samples[method] = get_time() - start;
        }
        println!("CAP_SAME trial={} reads=1024 direct_ms={} capability_ms={}", trial, samples[0], samples[1]);
    }
    checked(capability_call(CapabilityOp::Revoke,
        &CapabilityRequest { handle: own_handle, ..CapabilityRequest::default() }))?;
    println!("CAP_MATRIX_PASS trials=12");''')
source = replace(source, "fn ipc_worker(a: &mut Agent, principal: Peer, id: usize, method: usize, key: &str) -> Outcome<()> {", r'''
const PIPE_FRAME: usize = 26;

fn pipe_frame(principal: Peer, id: usize, pulse: usize) -> [u8; PIPE_FRAME] {
    let mut frame = [0; PIPE_FRAME];
    frame[..8].copy_from_slice(&principal.pid.to_le_bytes());
    frame[8..16].copy_from_slice(&principal.instance.to_le_bytes());
    frame[16..24].copy_from_slice(&81u64.to_le_bytes());
    frame[24..].copy_from_slice(&[id as u8, pulse as u8]);
    frame
}

fn ipc_worker(a: &mut Agent, principal: Peer, id: usize, method: usize, key: &str,
              pipe_fd: Option<usize>) -> Outcome<()> {''')
source = replace(source, "        let payload = loop {\n            if method == 2 {", r'''
        let payload = if let Some(fd) = pipe_fd {
            let mut frame = [0; PIPE_FRAME];
            assert_eq!(user_lib::read(fd, &mut frame), PIPE_FRAME as isize);
            assert_eq!(frame, pipe_frame(principal, id, pulse));
            [frame[24], frame[25]]
        } else { loop {
            if method == 2 {''')
source = replace(source, "                    break message.get(MESSAGE_HEADER..).ok_or(-5isize)?;",
                 "                    break <[u8; 2]>::try_from(&message[MESSAGE_HEADER..]).map_err(|_| -22isize)?;")
source = replace(source, "        };\n        assert_eq!(payload, [id as u8, pulse as u8]);",
                 "        }};\n        assert_eq!(payload, [id as u8, pulse as u8]);")
source = replace(source, "                let key = format!(\"n={n} trial={trial} method={method}\");\n                let mut peers = Vec::new();", r'''
                let key = format!("n={n} trial={trial} method={method}");
                let mut peers = Vec::new();
                let mut write_fds = Vec::new();''')
source = replace(source, "                for id in 0..n {\n                    let pid = checked(fork())?;", r'''
                for id in 0..n {
                    let pipe = if method >= 3 {
                        let mut fds = [0; 2];
                        if method == 3 { checked(user_lib::pipe(&mut fds))?; }
                        else { checked(user_lib::pipe_experiment_wait(&mut fds))?; }
                        Some(fds)
                    } else { None };
                    let pid = checked(fork())?;''')
source = replace(source, "                        let result = ipc_worker(a, principal, id, method, &key);", r'''
                        for &fd in &write_fds { user_lib::close(fd); }
                        if let Some([_, write_fd]) = pipe { user_lib::close(write_fd); }
                        let result = ipc_worker(a, principal, id, method, &key, pipe.map(|fds| fds[0]));''')
source = replace(source, "                    peers.push(a.peer(pid)?);", r'''
                    if let Some([read_fd, write_fd]) = pipe {
                        checked(user_lib::close(read_fd))?;
                        write_fds.push(write_fd);
                    }
                    peers.push(a.peer(pid)?);''')
source = replace(source, "                        a.send(peer, 81, &[id as u8, pulse as u8])?;", r'''
                        if method >= 3 {
                            let frame = pipe_frame(principal, id, pulse);
                            assert_eq!(user_lib::write(write_fds[id], &frame), PIPE_FRAME as isize);
                        } else {
                            a.send(peer, 81, &[id as u8, pulse as u8])?;
                        }''')
source = replace(source, "                for peer in peers { reap(peer)?; }",
                 "                for peer in peers { reap(peer)?; }\n"
                 "                for fd in write_fds { checked(user_lib::close(fd))?; }")
source = replace(source, "            for order in 0..3 {\n                let method = (order + trial) % 3;",
                 "            for order in 0..5 {\n                let method = (order + trial) % 5;")
source = replace(source, "IPC_MATRIX_PASS rounds=72", "IPC_MATRIX_PASS rounds=120")
path.write_text(source, encoding="utf-8")

# Benchmark-only single-reader wait queue. The default pipe path retains the stock behavior.
path = Path("os/src/fs/pipe.rs")
source = path.read_text(encoding="utf-8")
source = replace(source, "use crate::task::suspend_current_and_run_next;",
                 "use crate::task::{self, TaskControlBlock, suspend_current_and_run_next};")
source = replace(source, "    write_end: Option<Weak<Pipe>>,", "    write_end: Option<Weak<Pipe>>,\n"
                 "    experiment_wait: bool,\n    waiting_reader: Option<Weak<TaskControlBlock>>,")
source = replace(source, "            write_end: None,", "            write_end: None,\n"
                 "            experiment_wait: false,\n            waiting_reader: None,")
source = replace(source, "pub fn make_pipe(nonblocking_read: bool, nonblocking_write: bool)",
                 "pub fn make_pipe(nonblocking_read: bool, nonblocking_write: bool, experiment_wait: bool)")
source = replace(source, "    buffer.exclusive_access().set_write_end(&write_end);",
                 "    {\n        let mut ring = buffer.exclusive_access();\n"
                 "        ring.set_write_end(&write_end);\n        ring.experiment_wait = experiment_wait;\n    }")
source = replace(source, "                drop(ring_buffer);\n                suspend_current_and_run_next();\n                continue;\n            }\n            for _ in 0..loop_read", r'''
                if ring_buffer.experiment_wait {
                    let current = task::current_task().unwrap();
                    ring_buffer.waiting_reader = Some(Arc::downgrade(&current));
                    drop(current);
                    let context = task::block_current_task();
                    drop(ring_buffer);
                    task::schedule(context);
                } else {
                    drop(ring_buffer);
                    suspend_current_and_run_next();
                }
                continue;
            }
            for _ in 0..loop_read''')
source = replace(source, "                    ring_buffer.write_byte(unsafe { *byte_ref });",
                 "                    ring_buffer.write_byte(unsafe { *byte_ref });\n"
                 "                    if let Some(reader) = ring_buffer.waiting_reader.take().and_then(|w| w.upgrade()) {\n"
                 "                        task::wakeup_task(reader);\n                    }")
source += r'''

impl Drop for Pipe {
    fn drop(&mut self) {
        if self.writable {
            let reader = self.buffer.exclusive_access().waiting_reader.take().and_then(|w| w.upgrade());
            if let Some(reader) = reader { task::wakeup_task(reader); }
        }
    }
}
'''
path.write_text(source, encoding="utf-8")

path = Path("os/src/syscall/fs.rs")
source = path.read_text(encoding="utf-8")
source = replace(source, "pub fn sys_pipe(pipe: *mut usize, flags: usize) -> isize {\n    if flags & !3 != 0 {",
                 "pub fn sys_pipe(pipe: *mut usize, flags: usize) -> isize {\n    if flags & !7 != 0 || (flags & 4 != 0 && flags & 3 != 0) {")
source = replace(source, "make_pipe(flags & 1 != 0, flags & 2 != 0)",
                 "make_pipe(flags & 1 != 0, flags & 2 != 0, flags & 4 != 0)")
path.write_text(source, encoding="utf-8")

path = Path("user/src/file.rs")
with path.open("a", encoding="utf-8") as file:
    file.write("\n/// Point-to-point wait-queue baseline for isolated QEMU experiments.\n"
               "pub fn pipe_experiment_wait(fds: &mut [usize; 2]) -> isize {\n    sys_pipe(fds, 4)\n}\n")
