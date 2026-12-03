"""Workspace-scoped search and versioned project instructions."""
import hashlib
from pathlib import Path
import threading

from app.rag.code_index_builder import CodeIndexBuilder


class WorkspaceCodeIndex(CodeIndexBuilder):
    refresh_on_search = True
    _locks = {}
    _guard = threading.Lock()

    def __init__(self, *, root, cache_dir, validate):
        super().__init__(project_root=Path(root), cache_dir=cache_dir)
        self.validate = validate
        with self._guard:
            self.lock = self._locks.setdefault(str(self.cache_dir), threading.RLock())

    def search_code(self, query, top_k=5, *, prefer_vectors=False):
        with self.lock:
            self.validate()
            previous = self._load_json(self.manifest_path, {}).get('files') or {}
            documents = self._load_json(self.cache_path, {}).get('docs') or {}
            files, current_docs = {}, {}
            for path in self._source_files(self.project_root):
                relative = path.relative_to(self.project_root).as_posix()
                stat = path.stat()
                version = [stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size]
                cached = previous.get(relative) or {}
                if cached.get('version') == version and all(key in documents for key in cached.get('ids', [])):
                    files[relative] = cached
                    current_docs.update({key: documents[key] for key in cached['ids']})
                    continue
                docs = self._documents(self.project_root, path)
                digest = self._digest(path)
                after = path.stat()
                if version != [after.st_mtime_ns, after.st_ctime_ns, after.st_size]:
                    raise RuntimeError('WORKSPACE_FILE_CHANGED_DURING_INDEX')
                for doc in docs:
                    doc['metadata']['fileVersion'] = digest
                files[relative] = {'version': version, 'hash': digest,
                                   'ids': [doc['id'] for doc in docs]}
                current_docs.update({doc['id']: {'content': doc['content'], 'metadata': doc['metadata']} for doc in docs})
            self.validate()
            if files != previous:
                self._save_json(self.cache_path, {'docs': current_docs})
                self._save_json(self.manifest_path, {'root_path': str(self.project_root), 'files': files})
            result = super().search_code(query, top_k, prefer_vectors=prefer_vectors)
            self.validate()
            return result


def project_instructions(binding, relative_path='.'):
    root = Path(binding['workspaceRoot']).resolve(strict=True)
    relative = Path(relative_path)
    if relative.is_absolute() or '..' in relative.parts:
        raise PermissionError('Workspace-relative instruction scope required')
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        raise PermissionError('Instruction scope leaves the workspace')
    directory = target if target.is_dir() else target.parent
    directories = [root]
    for part in directory.relative_to(root).parts:
        directories.append(directories[-1] / part)
    records = []
    for parent in directories:
        path = parent / 'AGENTS.md'
        if not path.is_file():
            continue
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(root):
            raise PermissionError('Project instructions leave the workspace')
        before = path.stat()
        if before.st_size > 1_048_576:
            raise ValueError('Project instruction file exceeds the workspace text limit')
        data = path.read_bytes()
        after = path.stat()
        if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
            raise RuntimeError('PROJECT_INSTRUCTIONS_CHANGED_DURING_READ')
        records.append({'path': path.relative_to(root).as_posix(),
                        'sha256': hashlib.sha256(data).hexdigest(),
                        'content': data.decode('utf-8-sig')})
    return records
