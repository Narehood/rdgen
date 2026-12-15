"""Keep custom clients from selecting the stock RustDesk legacy installation."""

from pathlib import Path

LEGACY = '''    let subkey = get_subkey(IS1, false);
    if !get_reg_of(&subkey, "InstallLocation").is_empty() {
        return subkey;
    }
    let subkey = get_subkey(IS1, true);
    if !get_reg_of(&subkey, "InstallLocation").is_empty() {
        return subkey;
    }
'''
MARKER = '// RDGEN_ISOLATE_WINDOWS_INSTALL'


def patch_source(source):
    if MARKER in source:
        return source
    if source.count(LEGACY) != 1:
        raise ValueError('Windows legacy installation lookup changed; refusing to patch')
    replacement = (f'    {MARKER}\n'
                   '    if app_name.eq_ignore_ascii_case("RustDesk") {\n'
                   + ''.join('    ' + line + '\n' for line in LEGACY.splitlines())
                   + '    }\n')
    return source.replace(LEGACY, replacement, 1)


if __name__ == '__main__':
    path = Path('src/platform/windows.rs')
    path.write_text(patch_source(path.read_text(encoding='utf-8')), encoding='utf-8')
