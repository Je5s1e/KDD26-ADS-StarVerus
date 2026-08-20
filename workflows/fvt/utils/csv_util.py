import os
import sys
import re
import bisect
import pandas as pd
from collections import defaultdict


import time
from tqdm import tqdm

# python utils/csv_util.py exp_generation/fvt3/fvt3-page-acquisition-safety_relate_copy/project_0

# Function to find all .rs files in the repository
def find_rs_files(directory):
    rs_files = []
    for root, dirs, files in os.walk(directory):
        for file in files:
            if file.endswith('.rs'):
                rs_files.append(os.path.join(root, file))
    return rs_files

# Function to find the position of the matching closing brace
def _is_char_literal_start(text: str, idx: int) -> bool:
    """
    Heuristic to detect Rust char literal starting at idx.
    This avoids treating lifetimes like `'a` as strings.
    """
    if idx < 0 or idx >= len(text) or text[idx] != "'":
        return False
    j = idx + 1
    if j >= len(text):
        return False
    if text[j] in '\r\n':
        return False
    if text[j] == '\\':
        j += 1
        if j >= len(text):
            return False
        esc = text[j]
        if esc == 'x':
            if j + 2 >= len(text):
                return False
            hex_part = text[j + 1:j + 3]
            if not all(c in "0123456789abcdefABCDEF" for c in hex_part):
                return False
            j = j + 3
        elif esc == 'u':
            if j + 1 >= len(text) or text[j + 1] != '{':
                return False
            k = j + 2
            if k >= len(text):
                return False
            while k < len(text) and text[k] != '}':
                c = text[k]
                if c not in "0123456789abcdefABCDEF_":
                    return False
                k += 1
            if k >= len(text) or text[k] != '}':
                return False
            j = k + 1
        else:
            # simple escapes like \\n, \\t, \\\\, \\\'
            j = j + 1
    else:
        # single unicode char literal
        j = j + 1
    return j < len(text) and text[j] == "'"


def find_matching_brace(text, start_pos):
    """
    Find the position after the matching closing brace starting from start_pos.
    If the definition ends with a semicolon before any brace is found, return the position after ';'.
    Skip braces inside strings and comments to avoid mis-matching.
    """
    brace_count = 0
    started = False
    in_string = False
    string_char = None
    in_line_comment = False
    in_block_comment = False
    i = start_pos
    while i < len(text):
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ''

        if in_line_comment:
            if ch == '\n':
                in_line_comment = False
            i += 1
            continue

        if in_block_comment:
            if ch == '*' and nxt == '/':
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue

        if not in_string:
            if ch == '/' and nxt == '/':
                in_line_comment = True
                i += 2
                continue
            if ch == '/' and nxt == '*':
                in_block_comment = True
                i += 2
                continue

        if not in_string:
            if ch == '"' and (i == 0 or text[i - 1] != '\\'):
                in_string = True
                string_char = ch
                i += 1
                continue
            if ch == "'" and (i == 0 or text[i - 1] != '\\') and _is_char_literal_start(text, i):
                in_string = True
                string_char = ch
                i += 1
                continue
        elif ch == string_char and (i == 0 or text[i - 1] != '\\'):
            in_string = False
            string_char = None
            i += 1
            continue

        if not in_string and not in_line_comment and not in_block_comment:
            if not started and ch == ';':
                return i + 1
            if ch == '{':
                brace_count += 1
                started = True
            elif ch == '}':
                if started:
                    brace_count -= 1
                    if brace_count == 0:
                        return i + 1

        i += 1
    return len(text)

# Function to extract special types from function signature
def strip_turbofish(text):
    """Remove Rust turbofish syntax (::<...>) to keep call names clean."""
    result = []
    i = 0
    while i < len(text):
        if text.startswith('::', i):
            j = i + 2
            while j < len(text) and text[j].isspace():
                j += 1
            if j < len(text) and text[j] == '<':
                j += 1
                depth = 1
                while j < len(text) and depth > 0:
                    if text[j] == '<':
                        depth += 1
                    elif text[j] == '>':
                        depth -= 1
                    j += 1
                i = j
                continue
        result.append(text[i])
        i += 1
    return ''.join(result)


def extract_special_types(function_struct):
    # Regex to find type names after '<' or ':' (simple heuristic)
    type_pattern = re.compile(r'[<:]\s*([\w<>:, ]+)')
    special_types = type_pattern.findall(function_struct)
    # Clean and split types if necessary
    cleaned_types = []
    for t in special_types:
        # Remove any trailing characters after first non-word character
        t = re.split(r'[,\s]', t)[0]
        cleaned_types.append(t)
    return list(set(cleaned_types))

# Function to extract invoked functions within the function body
def extract_invoked_functions(function_struct):
    cleaned_struct = strip_turbofish(function_struct)
    invoked_pattern = re.compile(r'(?<!\w)([A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)\s*(?:!|\()')
    invoked_functions = invoked_pattern.findall(cleaned_struct)
    return list(set(invoked_functions))

# -----------------------------
# Struct extraction helpers
# -----------------------------
_BLOCK_COMMENT_RE = re.compile(r'/\*.*?\*/', re.DOTALL)
_LINE_COMMENT_RE = re.compile(r'//.*?$', re.MULTILINE)


def _strip_rust_comments(text: str) -> str:
    """Best-effort: remove Rust line/block comments for heuristics."""
    if not text:
        return ""
    text = _BLOCK_COMMENT_RE.sub("", text)
    text = _LINE_COMMENT_RE.sub("", text)
    return text


def _is_empty_struct_definition(struct_content: str) -> bool:
    """
    Return True if a struct definition has no fields/content.
    Examples considered empty:
    - `pub struct X;`
    - `struct X {}`
    - `struct X();`
    Note: tuple structs with fields (e.g. `struct X(u8);`) are NOT empty.
    """
    if not struct_content:
        return True
    s = struct_content.strip()

    # Unit / tuple struct form: ends with ';'
    if s.endswith(';'):
        s_no_comments = _strip_rust_comments(s)
        # Tuple struct: `struct X(...) ;`
        lpar = s_no_comments.find('(')
        rpar = s_no_comments.rfind(')')
        if lpar != -1 and rpar != -1 and lpar < rpar:
            inside = s_no_comments[lpar + 1:rpar].strip()
            return inside == ""
        # Pure unit struct: `struct X;`
        return True

    # Braced struct form: `struct X { ... }`
    lbrace = s.find('{')
    rbrace = s.rfind('}')
    if lbrace != -1 and rbrace != -1 and lbrace < rbrace:
        inside = _strip_rust_comments(s[lbrace + 1:rbrace]).strip()
        return inside == ""

    return False


def _is_tracked_struct_definition(struct_content: str) -> bool:
    """
    Return True if the struct definition is a tracked struct.
    """
    if not struct_content:
        return False
    return re.search(r'\btracked\s+struct\b', struct_content) is not None

# Function to extract structs from a Rust file
def extract_structs(source_code, filepath):
    filename = os.path.basename(filepath)

    # Regex pattern for struct definitions
    struct_pattern = re.compile(
        r'(?mx)'                                        # Multiline and verbose flags
        r'^\s*'                                         # Allow leading whitespace
        r'(?!//)'                                       # Exclude commented lines
        r'(?:'                                          # Visibility modifiers
        r'  (?:pub|priv|protected)\s*(?:\([^)]*\)\s*)?'
        r')?'
        r'(?:'                                          # Optional modifiers (tracked, ghost, etc. for Verus)
        r'  (?:tracked|ghost)\s*'
        r')*'
        r'\bstruct\s+'                                  # struct keyword with word boundary
        r'(\w+)'                                        # Capture struct name (Group 1)
        r'.*?'                                          # Lazy match any characters (generics, etc.)
        r'[\{;]',                                       # struct body start or semicolon for unit structs
        re.DOTALL
    )

    structs = []
    for struct_match in re.finditer(struct_pattern, source_code):
        struct_start = struct_match.start()
        # Skip leading newlines
        while struct_start < len(source_code) and source_code[struct_start] == '\n':
            struct_start += 1
        struct_name = struct_match.group(1)
        struct_body_start = struct_match.end() - 1  # Position of '{' or ';'
        struct_end = find_matching_brace(source_code, struct_body_start)
        struct_content = source_code[struct_start:struct_end].rstrip()

        # Skip empty/no-content structs unless it is a tracked struct
        # (tracked structs may start empty and still need to be recorded).
        if _is_empty_struct_definition(struct_content) and not _is_tracked_struct_definition(struct_content):
            continue

        # Identify the starting and ending line numbers
        start_line = source_code.count('\n', 0, struct_start) + 1
        end_line = source_code.count('\n', 0, struct_end) + 1

        structs.append({
            'function_unique_id_base': f"{filename}--{struct_name}",  # No impl for structs
            'filename': filepath,
            'implementation_name': '',
            'function_name': struct_name,
            'function_struct': struct_content,
            'start_line': start_line,
            'end_line': end_line,
            'start_index': struct_start,
            'end_index': struct_end,
            'special_types': [],
            'invoked_functions': [],
            'item_type': 'struct'
        })

    return structs


# Function to extract functions from a Rust file
def extract_functions(source_code, filepath):
    filename = os.path.basename(filepath)
    if not source_code:
        return []

    lines = source_code.splitlines()
    line_starts = []
    pos = 0
    for line in source_code.splitlines(keepends=True):
        line_starts.append(pos)
        pos += len(line)

    # NOTE:
    # Verus 函数签名中可能包含 `requires/ensures`，其内部量词经常出现 `{ ... }`。
    # 如果用 `.*?{` 的正则去找“函数体开始”，会误把量词的 `{` 当成函数体开括号，
    # 进而导致后续切片/删除函数时留下残片（例如 `#[verifier::external_body]` 单独遗留、逗号遗留、ensures 半截遗留）。
    #
    # 这里改为：
    # 1) 仅用正则定位 `fn name` 的起点；
    # 2) 再向后寻找真正的函数体 `{` —— 优先匹配“独占一行”的 `{`（Verus 风格常见），否则退化为第一个 `{`；
    # 3) 向上吸收紧贴签名的 `#[...]` 属性行，避免属性遗留。
    function_pattern = re.compile(
        r'(?mx)'                                        # Multiline and verbose flags
        r'^\s*'                                         # Allow leading whitespace
        r'(?!//)'                                       # Exclude commented lines
        r'(?:'                                          # Visibility modifiers
        r'  (?:pub(?:\s*\([^)]*\))?\s+|priv\s+|protected\s+)'
        r')?'
        r'(?:'                                          # Optional modifiers
        r'  (?:async|const|unsafe|extern|open|closed|broadcast|exec| \([^)]*\) | \/\*[^*]*\*\/)\s*'
        r')*'
        r'\bfn\s+'                                      # Function keyword with word boundary
        r'(\w+)\b',                                     # Capture function name (Group 1)
    )

    _ATTR_LINE_RE = re.compile(r'^\s*#\[[^\]]*\]\s*(?://.*)?$')

    def _extend_start_to_include_attrs(text: str, start_idx: int) -> int:
        i = start_idx
        while i > 0:
            prev_nl = text.rfind('\n', 0, i - 1)
            line_start = prev_nl + 1
            line = text[line_start:i].rstrip('\n')
            if _ATTR_LINE_RE.match(line):
                i = line_start
                continue
            break
        return i

    def _index_to_line_col(idx: int) -> tuple:
        if not line_starts:
            return (0, 0)
        idx = max(0, min(idx, len(source_code)))
        line_idx = bisect.bisect_right(line_starts, idx) - 1
        if line_idx < 0:
            line_idx = 0
        col = idx - line_starts[line_idx]
        return (line_idx, col)

    def _line_col_to_index(line_idx: int, col: int) -> int:
        if not line_starts:
            return 0
        if line_idx < 0:
            return 0
        if line_idx >= len(line_starts):
            return len(source_code)
        return min(line_starts[line_idx] + col, len(source_code))

    def _is_attribute_or_doc_line(line: str) -> bool:
        stripped = line.strip()
        return stripped.startswith('#[') or stripped.startswith('///')

    def _find_next_toplevel_function_start(lines: list, start_idx: int, base_indent_len: int) -> int:
        fn_pattern = r'^\s*(pub(?:\s*\([^)]*\))?\s+)?(proof\s+|spec\s+|open\s+spec\s+|closed\s+spec\s+)?fn\s+\w+'
        for i in range(start_idx, len(lines)):
            line = lines[i]
            stripped = line.strip()
            if not stripped or stripped.startswith('//'):
                continue
            indent_len = len(line) - len(line.lstrip())
            if indent_len > base_indent_len:
                continue
            if re.match(fn_pattern, stripped):
                return i
        return -1

    def _find_body_brace_index(fn_start_line_idx: int) -> int:
        if not lines or fn_start_line_idx < 0:
            return -1
        fn_indent = len(lines[fn_start_line_idx]) - len(lines[fn_start_line_idx].lstrip())
        for i in range(fn_start_line_idx, len(lines)):
            line = lines[i]
            stripped = line.strip()
            if not stripped or stripped.startswith('//'):
                continue
            if '{' not in line:
                continue

            current_indent = len(line) - len(line.lstrip())
            if current_indent > fn_indent + 4:
                continue

            col = line.index('{')
            before_brace = line[:col].strip()
            if '==>' in before_brace or 'implies' in before_brace:
                continue
            if re.search(r'\b(forall|exists)\s*\|', before_brace):
                continue

            if stripped == '{' or not before_brace:
                return _line_col_to_index(i, col)

            skip_patterns = ['let ', '= ', 'return ', '({', 'if ', 'match ', 'while ', 'for ', 'loop ']
            if any(pattern in before_brace for pattern in skip_patterns):
                continue

            return _line_col_to_index(i, col)
        return -1

    def _find_declaration_end_index(fn_start_line_idx: int, body_line_idx: int) -> int:
        if not lines or fn_start_line_idx < 0:
            return -1
        fn_indent = len(lines[fn_start_line_idx]) - len(lines[fn_start_line_idx].lstrip())
        last_idx = min(body_line_idx if body_line_idx >= 0 else len(lines) - 1, len(lines) - 1)
        for i in range(fn_start_line_idx, last_idx + 1):
            line = lines[i]
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith('//'):
                continue
            if _is_attribute_or_doc_line(line):
                continue
            indent_len = len(line) - len(line.lstrip())
            if i != fn_start_line_idx and indent_len < fn_indent:
                break
            code_line = line.split('//', 1)[0]
            if '{' in code_line:
                return -1
            semicolon_idx = code_line.find(';')
            if semicolon_idx != -1:
                return _line_col_to_index(i, semicolon_idx + 1)
        return -1
    
    # Capture everything between 'impl' and '{'
    # Allow `impl<'a, T>` (no whitespace after impl).
    impl_pattern = re.compile(
        r'\bimpl\b\s*(.*?)\s*\{',
        re.DOTALL
    )

    # Find all implementation blocks
    impl_blocks = {}
    for impl_match in re.finditer(impl_pattern, source_code):
        impl_start = impl_match.end()  # Start of impl block content
        impl_name = impl_match.group(1).strip()
        impl_end = find_matching_brace(source_code, impl_match.start())
        impl_blocks[(impl_start, impl_end)] = impl_name

    # Find all functions
    functions = []
    for func_match in re.finditer(function_pattern, source_code):
        func_start = func_match.start()
        while source_code[func_start] == '\n':
            func_start += 1
        func_name = func_match.group(1)
        
        # Skip functions that start with '__'
        if func_name.startswith('__'):
            continue
            
        # 吸收紧贴函数签名的属性行（例如 #[verifier::external_body]）
        func_start = _extend_start_to_include_attrs(source_code, func_start)

        fn_line_idx, _ = _index_to_line_col(func_match.start())
        body_brace = _find_body_brace_index(fn_line_idx)
        body_line_idx, _ = _index_to_line_col(body_brace) if body_brace != -1 else (-1, 0)
        decl_end = _find_declaration_end_index(fn_line_idx, body_line_idx)
        if decl_end != -1:
            func_end = decl_end
            function_struct = source_code[func_start:func_end].rstrip()
        else:
            if body_brace == -1:
                continue
            func_end = find_matching_brace(source_code, body_brace)

            # 关键修复：若范围内包含下一个顶层函数，则截断到该函数之前
            end_line_idx, _ = _index_to_line_col(max(func_end - 1, 0))
            base_indent_len = len(lines[fn_line_idx]) - len(lines[fn_line_idx].lstrip())
            next_fn_idx = _find_next_toplevel_function_start(lines, fn_line_idx + 1, base_indent_len)
            if next_fn_idx != -1 and next_fn_idx <= end_line_idx:
                actual_end = next_fn_idx - 1
                while actual_end > fn_line_idx:
                    prev_line = lines[actual_end]
                    if not prev_line.strip() or _is_attribute_or_doc_line(prev_line):
                        actual_end -= 1
                        continue
                    break
                if actual_end > fn_line_idx:
                    func_end = _line_col_to_index(actual_end, len(lines[actual_end]))
            function_struct = source_code[func_start:func_end].rstrip()
        
        # Check if the function is a spec or proof function
        # Extract the function declaration part to check for spec/proof modifiers
        func_declaration = source_code[func_start:func_match.end()]
        
        # Skip spec fn and proof fn
        if re.search(r'\bspec\s+fn\s+', func_declaration):
            continue
        if re.search(r'\bproof\s+fn\s+', func_declaration):
            continue

        # Determine if the function is within an impl block
        implementation_name = ''
        for (impl_start, impl_end), impl_name in impl_blocks.items():
            if impl_start <= func_start < impl_end:
                implementation_name = impl_name
                break
        # Post-process implementation name to keep the first line only
        if implementation_name:
            implementation_name = implementation_name.split('\n')[0].strip()

        # Extract special types and invoked functions
        special_types = extract_special_types(function_struct)
        invoked_functions = extract_invoked_functions(function_struct)

        # Build function_unique_id
        function_unique_id_base = f"{filename}-{implementation_name}-{func_name}"

        # Identify the starting and ending line numbers of the function
        start_line = source_code.count('\n', 0, func_start) + 1
        end_line = source_code.count('\n', 0, func_end) + 1

        functions.append({
            'function_unique_id_base': function_unique_id_base,  # Store base id for later numbering
            'filename': filepath,
            'implementation_name': implementation_name,
            'function_name': func_name,
            'function_struct': function_struct,
            'start_line': start_line,
            'end_line': end_line,
            'start_index': func_start,
            'end_index': func_end,
            'special_types': special_types,
            'invoked_functions': invoked_functions,
            'item_type': 'function'
        })

    return functions


def normalize_impl_name(impl_name):
    if not impl_name:
        return ''
    impl_name = impl_name.strip()
    if ' for ' in impl_name:
        impl_name = impl_name.split(' for ', 1)[1]
    impl_name = re.sub(r'<.*?>', '', impl_name)
    return impl_name.strip()


def build_call_adjacency(df, name_to_indices):
    adjacency = defaultdict(set)
    for index, row in df.iterrows():
        caller_id = row['function_unique_id']
        adjacency.setdefault(caller_id, set())
        invoked_functions = row['invoked_functions']
        if not isinstance(invoked_functions, list):
            continue
        for invoked_function in invoked_functions:
            if invoked_function in name_to_indices:
                for target_index in name_to_indices[invoked_function]:
                    callee_id = df.at[target_index, 'function_unique_id']
                    adjacency[caller_id].add(callee_id)
    return adjacency


def compute_weights(adjacency):
    memo = {}
    visiting = set()

    def dfs(node):
        if node in memo:
            return memo[node]
        if node in visiting:
            # Cycle detected; treat as leaf to avoid infinite recursion.
            memo[node] = 1
            return 1
        visiting.add(node)
        children = adjacency.get(node, set())
        if not children:
            value = 1
        else:
            value = max(dfs(child) for child in children) + 1
        visiting.remove(node)
        memo[node] = value
        return value

    for node in adjacency.keys():
        dfs(node)

    return memo

# Main processing function
def process_repository(repo_path):
    rs_files = find_rs_files(repo_path)
    all_functions = []

    print("Extracting functions and structs from Rust files...")
    for file_path in tqdm(rs_files, desc="Processing files"):
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                source_code = f.read()
            filepath_local = os.path.relpath(file_path, repo_path)
            functions = extract_functions(source_code, filepath_local)
            structs = extract_structs(source_code, filepath_local)
            all_functions.extend(functions)
            all_functions.extend(structs)
        except Exception as e:
            print(f"Error processing file {file_path}: {e}")

    if not all_functions:
        print("No functions found in the repository.")
        return

    df = pd.DataFrame(all_functions)

    # Build mapping from function_name to list of indices
    name_to_indices = defaultdict(list)
    for index, row in df.iterrows():
        func_name = row['function_name']
        name_to_indices[func_name].append(index)
        impl_name = normalize_impl_name(row['implementation_name'])
        if impl_name:
            name_to_indices[f"{impl_name}::{func_name}"].append(index)

    # Initialize 'exist_in' and 'called_function_name' field as empty lists
    df['exist_in'] = [[] for _ in range(len(df))]
    df['called_function_name'] = [[] for _ in range(len(df))]

    print("Mapping function invocations...")
    # For each function, process its 'invoked_functions'
    for index, row in tqdm(df.iterrows(), total=df.shape[0], desc="Mapping invocations"):
        function_unique_id = row['function_unique_id_base']
        invoked_functions = row['invoked_functions']
        called_fvt_funcs = set()
        for invoked_function in invoked_functions:
            if invoked_function in name_to_indices:
                for invoked_index in name_to_indices[invoked_function]:
                    # Add current function's function_unique_id to the 'exist_in' of the invoked function
                    df.at[invoked_index, 'exist_in'].append(function_unique_id)
                    # Add the called function's name to 'called_function_name' if it's not the function itself
                    if invoked_index != index:
                        called_fvt_funcs.add(df.at[invoked_index, 'function_name'])
        df.at[index, 'called_function_name'] = list(called_fvt_funcs)

    # Handle duplicate function_unique_ids
    unique_id_counts = defaultdict(int)
    function_unique_ids = []
    for index, row in df.iterrows():
        base_id = row['function_unique_id_base']
        unique_id_counts[base_id] += 1
        if unique_id_counts[base_id] > 1:
            # Append a number to make it unique
            unique_id = f"{base_id}_{unique_id_counts[base_id]}"
        else:
            unique_id = base_id
        function_unique_ids.append(unique_id)
    df['function_unique_id'] = function_unique_ids

    # Update 'exist_in' to use the numbered unique IDs
    # Build a mapping from base_id to numbered unique_id
    base_id_to_unique_id = dict(zip(df['function_unique_id_base'], df['function_unique_id']))
    for index, row in df.iterrows():
        exist_in_list = row['exist_in']
        numbered_exist_in = [base_id_to_unique_id.get(id, id) for id in exist_in_list]
        df.at[index, 'exist_in'] = numbered_exist_in

    adjacency = build_call_adjacency(df, name_to_indices)
    weight_map = compute_weights(adjacency)
    special_zero_weights = {'inv', 'relate'}
    weights = []
    for index, row in df.iterrows():
        func_id = row['function_unique_id']
        func_name = row['function_name']
        if row.get('item_type') == 'struct':
            weight = 0
        else:
            weight = 0 if func_name in special_zero_weights else weight_map.get(func_id, 1)
        weights.append(weight)
    df['weight'] = weights

    # Convert list columns to comma-separated strings
    df['special_types'] = df['special_types'].apply(lambda x: ', '.join(x))
    df['invoked_functions'] = df['invoked_functions'].apply(lambda x: ', '.join(x))
    df['exist_in'] = df['exist_in'].apply(lambda x: ', '.join(x))
    df['called_function_name'] = df['called_function_name'].apply(lambda x: ', '.join(x))

    # Drop the 'function_unique_id_base' column as it's no longer needed
    df = df.drop(columns=['function_unique_id_base'])

    # Get the directory name from repo_path (e.g., 'fvt1-mem-region-init' from 'dataset/X_code/fvt1-mem-region-init')
    dir_name = os.path.basename(repo_path)
    
    # Create output directory path: the repository directory being processed.
    # For example: running the script on "dataset/X_code/fvt1-mem-region-init"
    # will write the CSV into that directory.
    output_dir = repo_path
    
    # Create the output directory if it doesn't exist
    os.makedirs(output_dir, exist_ok=True)
    
    # Output the DataFrame to CSV with the directory name
    output_csv = f'output.csv'
    output_path = os.path.join(output_dir, output_csv)
    df.to_csv(output_path, index=False)
    print(f"Data successfully written to {output_path}")

def update_csv_line_numbers(project_dir: str, csv_path: str = None, logger=None) -> bool:
    """
    更新 CSV 文件中的函数位置信息（start_line / end_line / function_struct）。
    
    当项目文件被修改后（如步骤二替换文件内容），需要重新解析文件
    并更新 CSV 中保存的位置信息与结构信息。
    
    Args:
        project_dir: 项目目录路径
        csv_path: CSV 文件路径，默认为 project_dir/output.csv
        logger: 可选的日志记录器，如果提供则使用 logger 输出，否则使用 print
    
    Returns:
        是否更新成功
    """
    def log_info(msg):
        if logger:
            logger.info(msg)
        else:
            print(msg)

    def log_debug(msg):
        if logger:
            logger.debug(msg)
        else:
            # 没有 logger 时才直接输出详细信息
            print(msg)
    
    def log_warning(msg):
        if logger:
            logger.warning(msg)
        else:
            print(f"警告：{msg}")
    
    def log_error(msg):
        if logger:
            logger.error(msg)
        else:
            print(f"错误：{msg}")
    
    if csv_path is None:
        csv_path = os.path.join(project_dir, 'output.csv')
    
    if not os.path.exists(csv_path):
        log_error(f"CSV 文件不存在：{csv_path}")
        return False
    
    # 读取现有 CSV
    df = pd.read_csv(csv_path)
    
    # 按文件名分组处理
    files_to_process = df['filename'].unique()
    
    for filename in files_to_process:
        file_path = os.path.join(project_dir, filename)
        if not os.path.exists(file_path):
            log_warning(f"文件不存在，跳过：{file_path}")
            continue
        
        # 读取文件内容
        with open(file_path, 'r', encoding='utf-8') as f:
            source_code = f.read()
        
        # 获取该文件中的所有项（函数和结构体）
        file_mask = df['filename'] == filename
        
        for idx in df[file_mask].index:
            row = df.loc[idx]
            item_type = row['item_type']
            func_name = row['function_name']
            impl_name = row['implementation_name'] if pd.notna(row['implementation_name']) else ''
            old_func_struct = row['function_struct']
            
            # 尝试在源代码中找到该函数/结构体的新位置
            new_start, new_end, new_struct = find_item_position(
                source_code, func_name, impl_name, item_type, old_func_struct
            )
            
            if new_start is not None:
                df.at[idx, 'start_line'] = new_start
                df.at[idx, 'end_line'] = new_end
                df.at[idx, 'function_struct'] = new_struct
                # 逐项更新信息很冗长：仅写入 DEBUG，避免刷屏终端
                log_debug(f"  ✓ 更新 {func_name}: 行 {row['start_line']}->{new_start}, {row['end_line']}->{new_end}")
            else:
                # 未找到属于异常情况：保留为 warning
                log_warning(f"  ⚠ 未找到 {func_name}，保持原有行号")
    
    # 写回 CSV
    df.to_csv(csv_path, index=False)
    log_info(f"CSV 位置信息更新完成：{csv_path}")
    return True


def find_item_position(source_code: str, func_name: str, impl_name: str, 
                       item_type: str, old_struct: str) -> tuple:
    """
    在源代码中查找函数或结构体的位置。
    
    Args:
        source_code: 源代码内容
        func_name: 函数/结构体名称
        impl_name: impl 块名称（对于函数）
        item_type: 项类型 ('function' 或 'struct')
        old_struct: 旧的函数/结构体代码（用于匹配）
    
    Returns:
        (start_line, end_line, new_struct) 或 (None, None, None)
    """
    if item_type == 'function':
        # 提取函数
        functions = extract_functions(source_code, "")
        for func in functions:
            if func['function_name'] == func_name:
                # 如果有 impl_name，需要匹配
                func_impl = func.get('implementation_name', '')
                if impl_name:
                    # 标准化 impl 名称进行比较
                    if normalize_impl_name(func_impl) == normalize_impl_name(impl_name):
                        return (func['start_line'], func['end_line'], func['function_struct'])
                else:
                    # 没有 impl_name 的函数
                    if not func_impl:
                        return (func['start_line'], func['end_line'], func['function_struct'])
    elif item_type == 'struct':
        # 提取结构体
        structs = extract_structs(source_code, "")
        for struct in structs:
            if struct['function_name'] == func_name:
                return (struct['start_line'], struct['end_line'], struct['function_struct'])
    
    return (None, None, None)


if __name__ == "__main__":
    # repo_path = '/Users/farewell/Desktop/rag_verus/verismo-main/source/verismo/src/lock'
    repo_path = sys.argv[1]
    process_repository(repo_path.rstrip("/"))
