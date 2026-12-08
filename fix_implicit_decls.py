#!/usr/bin/env python3
import re
import os
import sys
import shutil

def parse_build_log(log_path):
    errors = []
    # Enhanced Regex: matches smart quotes, straight quotes, or unquoted function declarations in warnings/errors
    pattern = re.compile(
        r'^([^:\s]+):(\d+):\d+:\s+(?:warning|error):\s+implicit declaration of function\s+[\‘\u2018\'"]([^\'’\'"]+)[\’\u2019\'"]',
        re.MULTILINE | re.IGNORECASE
    )
    
    if not os.path.exists(log_path):
        print(f"Error: Build log '{log_path}' not found.")
        sys.exit(1)
        
    with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
        content = f.read()
        
    for match in pattern.finditer(content):
        filepath, line_no, func_name = match.groups()
        errors.append({
            'file': filepath,
            'line': int(line_no),
            'func': func_name
        })
    return errors

def resolve_header(func_name, filepath=''):
    """Maps kernel tracepoints and subsystem functions to their proper header files."""
    # Android/FSTrace / DataRead trace functions
    if 'android_fstrace' in func_name or 'android_fs_' in func_name or 'dataread' in func_name:
        return '<trace/events/android_fs.h>'
    # F2FS subsystem tracepoints and helpers
    elif 'f2fs_' in func_name or 'f2fs' in filepath:
        return '<trace/events/f2fs.h>'
    # Ext4 subsystem tracepoints and helpers
    elif 'ext4_' in func_name or 'ext4' in filepath:
        return '<trace/events/ext4.h>'
    # CPU Frequency / Cpufreq subsystem
    elif 'frequency' in func_name or 'cpufreq' in filepath:
        return '<linux/cpufreq.h>'
    # Generic tracepoints
    elif func_name.startswith('trace_'):
        # Extract subsystem name e.g., trace_f2fs_* -> f2fs
        parts = func_name.split('_')
        if len(parts) > 1:
            subsys = parts[1]
            return f'<trace/events/{subsys}.h>'
            
    return None

def main():
    if len(sys.argv) < 2:
        print("Usage: python3 fix_implicit_decls.py <build_log> [kernel_source_dir]")
        sys.exit(1)
        
    log_path = sys.argv[1]
    kernel_dir = sys.argv[2] if len(sys.argv) > 2 else "."
    
    errors = parse_build_log(log_path)
    print(f"[*] Detected {len(errors)} implicit declaration issues.")
    
    fixes_by_file = {}
    for err in errors:
        fpath = err['file']
        if fpath not in fixes_by_file:
            fixes_by_file[fpath] = set()
        fixes_by_file[fpath].add((err['func'], fpath))
        
    for fpath, items in fixes_by_file.items():
        abs_path = os.path.join(kernel_dir, fpath)
        if not os.path.exists(abs_path):
            print(f"[!] Warning: File {abs_path} not found on disk, skipping.")
            continue
            
        funcs = [item[0] for item in items]
        print(f"[*] Processing {fpath} for functions: {funcs}")
        
        # Create backup
        backup_path = abs_path + ".bak"
        if not os.path.exists(backup_path):
            shutil.copy2(abs_path, backup_path)
            
        with open(abs_path, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
            
        # Find position of last #include directive
        last_include_idx = 0
        for idx, line in enumerate(lines):
            if line.strip().startswith('#include'):
                last_include_idx = idx
                
        headers_to_add = set()
        for func, fp in items:
            hdr = resolve_header(func, fp)
            if hdr:
                include_statement = f"#include {hdr}\n"
                if include_statement not in ''.join(lines):
                    headers_to_add.add(include_statement)
            else:
                extern_decl = f"extern void {func}(void);\n"
                if extern_decl not in ''.join(lines):
                    headers_to_add.add(extern_decl)
                    
        if headers_to_add:
            lines[last_include_idx + 1:last_include_idx + 1] = list(headers_to_add)
            with open(abs_path, 'w', encoding='utf-8') as f:
                f.writelines(lines)
            print(f"[+] Successfully patched {fpath} with {len(headers_to_add)} additions.")
        else:
            print(f"[-] No automatic header mapping found for functions in {fpath}.")

if __name__ == '__main__':
    main()
