"""
俄羅斯方塊 bot：從畫面、試算到按鍵的教學範例。
使用方式 python tetris_bot_simple.py --check 先檢查座標與辨識 NEXT
使用方式 python tetris_bot_simple.py --play 讓 bot 自動玩遊戲
"""

import argparse
import sys
import time
import traceback

import pyautogui


# 關閉 PyAutoGUI 每次呼叫的預設暫停；按鍵間隔由 KEY_DELAY 明確控制。
PYAUTOGUI_PAUSE = 0.0
pyautogui.PAUSE = PYAUTOGUI_PAUSE

# 先用 capture_coordinates.py 量好，再填入自己的螢幕座標。
# 左上、右上都是盤面「內側」邊界；格子高度依照盤面寬度推算。
BOARD_TOP_LEFT = (328,246)# 例如 (246, 233)
BOARD_TOP_RIGHT = (583,246)# 例如 (556, 233)
# 框住 NEXT 最上面的一塊，不要包含第二塊。
NEXT_TOP_LEFT = (599,288)
NEXT_BOTTOM_RIGHT = (653,332)

ROWS, COLS = 20, 10
FULL_ROW_MASK = (1 << COLS) - 1
COLUMN_BITS = tuple(1 << col for col in range(COLS))
# 評分權重：消行獎勵；高度、洞數、落差懲罰；落點列數獎勵。
LINE_CLEAR_WEIGHT = 80      # 每消一行的基礎獎勵
MULTI_CLEAR_BONUS = 20      # 多行消除的額外組合獎勵
HOLE_WEIGHT = 50            # 每個洞的懲罰
HEIGHT_WEIGHT = 4          # aggregate height：各欄高度總和
MAX_HEIGHT_WEIGHT = 6      # 最高欄高度懲罰
BUMPINESS_WEIGHT = 3       # 相鄰欄位每一格高低差懲罰
ROW_WEIGHT = 1             # row 越大代表落得越低
NEXT_WEIGHT = 0.4          # NEXT 評分佔比；降低可減少為下一塊犧牲盤面
START_DELAY = 5            # 切回遊戲的時間
# 按鍵以批次送出；若漏按，把 KEY_DELAY 微調到 0.03～0.05 秒。
KEY_DELAY = 0.025          # 批次按鍵間隔；若漏按，可調到 0.03～0.05 秒
SETTLE_DELAY = 0.4         # 落地／消行後等待時間；若誤判，可調回 0.5～0.7 秒
RETRY_DELAY = 0.1           # 盤面比對重拍間隔；避免過密截圖，給動畫時間穩定
RETRY_COUNT = 50            # 最多重拍 50 次（不含第一次），重試等待最多約 5 秒
STABLE_MATCHES_REQUIRED = 2 # 連續幾次盤面相符才確認，避免剛好拍到動畫畫面
RECOVERY_STABLE_READS = 8   # 預期不符時，實際盤面需連續穩定約 0.7 秒才可接管
RECOVERY_RETRY_COUNT = 20   # 重試上限後額外等最多 2 秒，等待動畫／下落停止
ACTIVE_PIECE_READ_ATTEMPTS = 3 # NEXT 不明時確認活動方塊的最多截圖次數
BOARD_READ_ATTEMPTS = 3        # 啟動或檢查畫面時，無效盤面重讀次數
NEXT_READ_ATTEMPTS = 3        # NEXT 顏色短暫辨識失敗時的重拍次數
RETRY_LOG_INTERVAL = 10     # 每隔幾次重試輸出一次差異摘要
DIFF_PREVIEW_COUNT = 5      # 每次差異摘要最多列出幾個格子
CELL_SAMPLE_OFFSET_RATIO = 0.2 # 格子中心外取樣距離，降低單點雜訊
CELL_OCCUPIED_VOTES = 3     # 5 個取樣點至少 3 點非黑才視為已佔用
CELL_DELTA_TOLERANCE = 1    # 恢復時容許一格讀取誤差
EMPTY_MAX_SUM = 140        # 黑色是 (0, 0, 0)；容許截圖有少量雜訊
COLOR_DISTANCE = 40
MIN_COLOR_PIXELS = 10
TOP_ROWS_TO_IGNORE = 4     # 比對時忽略上方動態列；預測盤面進入這些列時會停止

# 每種方塊的初始方向。1 代表有方塊，0 代表空白。
SHAPES = {
    "I": [[1, 1, 1, 1]],
    "J": [[1, 0, 0], [1, 1, 1]],
    "L": [[0, 0, 1], [1, 1, 1]],
    "O": [[1, 1], [1, 1]],
    "S": [[0, 1, 1], [1, 1, 0]],
    "T": [[0, 1, 0], [1, 1, 1]],
    "Z": [[1, 1, 0], [0, 1, 1]],
}

# 這是 NEXT 的顏色，盤面上方塊的顏色不一定相同。
COLORS = {
    "I": (0, 221, 242), "J": (0, 106, 254),
    "L": (254, 127, 0), "O": (255, 233, 2),
    "S": (8, 216, 10), "T": (171, 46, 204), "Z": (228, 33, 11),
}

# 初始方向、順時針轉 1、2、3 次之後的左邊界欄號。
# 遊戲可能因轉向、牆或障礙物而產生位移；實際結果仍須檢查。
START_COLS = {
    "I": [3, 5], "J": [3, 4, 3, 3], "L": [3, 4, 3, 3],
    "O": [4], "S": [3, 4], "T": [3, 4, 3, 3], "Z": [3, 4],
}


def check_settings():
    """座標未填好時停止，避免對錯誤的位置取樣。"""
    points = (BOARD_TOP_LEFT, BOARD_TOP_RIGHT, NEXT_TOP_LEFT, NEXT_BOTTOM_RIGHT)
    if any(p is None for p in points):
        raise ValueError("請先在程式開頭填好盤面與 NEXT 的四個座標。")
    if not 0 <= TOP_ROWS_TO_IGNORE <= ROWS - 4:
        raise ValueError("TOP_ROWS_TO_IGNORE 必須介於 0 與 ROWS - 4 之間。")
    if (PYAUTOGUI_PAUSE < 0 or KEY_DELAY < 0
            or SETTLE_DELAY < 0 or RETRY_DELAY <= 0
            or STABLE_MATCHES_REQUIRED < 1
            or RETRY_COUNT < STABLE_MATCHES_REQUIRED
            or RECOVERY_STABLE_READS < 1
            or RECOVERY_RETRY_COUNT < RECOVERY_STABLE_READS
            or ACTIVE_PIECE_READ_ATTEMPTS < 1
            or BOARD_READ_ATTEMPTS < 1
            or NEXT_READ_ATTEMPTS < 1
            or not 0 < CELL_SAMPLE_OFFSET_RATIO < 0.5
            or not 1 <= CELL_OCCUPIED_VOTES <= 5
            or CELL_DELTA_TOLERANCE < 0
            or RETRY_LOG_INTERVAL < 1):
        raise ValueError("落地等待、盤面重試或穩定確認設定不正確。")
    if BOARD_TOP_RIGHT[0] <= BOARD_TOP_LEFT[0]:
        raise ValueError("盤面右上角必須在左上角的右邊。")
    if abs(BOARD_TOP_RIGHT[1] - BOARD_TOP_LEFT[1]) > 2:
        raise ValueError("盤面左右上角高度不同，請重新量測。")
    if (NEXT_BOTTOM_RIGHT[0] <= NEXT_TOP_LEFT[0]
            or NEXT_BOTTOM_RIGHT[1] <= NEXT_TOP_LEFT[1]):
        raise ValueError("NEXT 矩形的座標不正確。")
    for piece in SHAPES:
        piece_rotations = ROTATED_SHAPES[piece]
        start_cols = START_COLS.get(piece, [])
        if len(start_cols) != len(piece_rotations):
            raise ValueError(f"{piece} 的 START_COLS 數量與不重複旋轉方向不一致。")
        for turns, rotated in enumerate(piece_rotations):
            if not 0 <= start_cols[turns] <= COLS - len(rotated[0]):
                raise ValueError(f"{piece} 旋轉 {turns} 次後的 START_COLS 超出盤面寬度。")


def cell_center(row, col):
    """第 row 列、第 col 欄的中心點，列和欄都從 0 開始。"""
    size = (BOARD_TOP_RIGHT[0] - BOARD_TOP_LEFT[0]) / COLS
    x = BOARD_TOP_LEFT[0] + (col + 0.5) * size
    y = BOARD_TOP_LEFT[1] + (row + 0.5) * size
    return round(x), round(y)


def read_board(image):
    """每格取中心與四周共 5 點多數決，回傳 20 列、10 欄的 0/1 清單。"""
    cell_size = (BOARD_TOP_RIGHT[0] - BOARD_TOP_LEFT[0]) / COLS
    offset = max(1, round(cell_size * CELL_SAMPLE_OFFSET_RATIO))
    sample_offsets = ((0, 0), (-offset, 0), (offset, 0), (0, -offset), (0, offset))
    board = []
    for row in range(ROWS):
        line = []
        for col in range(COLS):
            center_x, center_y = cell_center(row, col)
            occupied_votes = 0
            for dx, dy in sample_offsets:
                rgb = image.getpixel((center_x + dx, center_y + dy))[:3]
                if sum(rgb) > EMPTY_MAX_SUM:
                    occupied_votes += 1
            line.append(1 if occupied_votes >= CELL_OCCUPIED_VOTES else 0)
        board.append(line)
    return board


def is_valid_board(board):
    """確認盤面形狀正確，且每格都是 0 或 1。"""
    return (
        isinstance(board, list)
        and len(board) == ROWS
        and all(isinstance(line, list) and len(line) == COLS for line in board)
        and all(cell in (0, 1) for line in board for cell in line)
    )


def capture_image():
    """截取畫面；暫時性的截圖失敗交由呼叫端重試。"""
    try:
        return pyautogui.screenshot()
    except pyautogui.FailSafeException:
        raise
    except (OSError, ValueError, IndexError, AttributeError, TypeError):
        return None


def read_board_safely(image):
    """安全辨識盤面，資料形狀無效時回傳 None。"""
    if image is None:
        return None
    try:
        board = read_board(image)
    except (OSError, ValueError, IndexError, AttributeError, TypeError):
        return None
    return board if is_valid_board(board) else None


def capture_board():
    """安全讀取盤面；截圖或座標暫時失敗時回傳 None，交由重試流程處理。"""
    return read_board_safely(capture_image())


def capture_screen_with_board():
    """啟動或檢查畫面時，重讀數次直到取得有效盤面。"""
    for attempt in range(BOARD_READ_ATTEMPTS):
        image = capture_image()
        board = read_board_safely(image)
        if board is not None:
            return image, board
        print(f"盤面截圖無效（第 {attempt + 1}/{BOARD_READ_ATTEMPTS} 次），重試中。")
        if attempt + 1 < BOARD_READ_ATTEMPTS:
            time.sleep(RETRY_DELAY)
    return None, None


def read_next(image):
    """掃描 NEXT 第一塊的矩形，票數最多的顏色代表方塊種類。"""
    votes = {name: 0 for name in COLORS}
    for y in range(NEXT_TOP_LEFT[1], NEXT_BOTTOM_RIGHT[1], 2):
        for x in range(NEXT_TOP_LEFT[0], NEXT_BOTTOM_RIGHT[0], 2):
            rgb = image.getpixel((x, y))[:3]
            for name, color in COLORS.items():
                distance = sum((rgb[i] - color[i]) ** 2 for i in range(3))
                if distance <= COLOR_DISTANCE ** 2:
                    votes[name] += 1
                    break
    winner = max(votes, key=votes.get)
    return (winner if votes[winner] >= MIN_COLOR_PIXELS else None), votes


def read_next_safely(image):
    """NEXT 截圖失敗或辨識結果無效時回傳 None，讓呼叫端退回單步評估。"""
    if image is None:
        return None, {}
    try:
        piece, votes = read_next(image)
    except (OSError, ValueError, IndexError, AttributeError, TypeError):
        return None, {}
    return (piece if piece in SHAPES else None), votes


def read_next_with_retries():
    """短暫讀不到 NEXT 時重拍幾次，最後回傳辨識結果或 None。"""
    votes = {}
    for attempt in range(NEXT_READ_ATTEMPTS):
        piece, votes = read_next_safely(capture_image())
        if piece is not None:
            return piece, votes
        if attempt + 1 < NEXT_READ_ATTEMPTS:
            time.sleep(RETRY_DELAY)
    return None, votes


def rotate(shape):
    """順時針旋轉 90 度。"""
    return [list(row) for row in zip(*shape[::-1])]


def rotations(shape):
    """依轉動次數列出不重複的形狀。"""
    result = []
    while shape not in result:
        result.append(shape)
        shape = rotate(shape)
    return result


def shape_row_masks(shape):
    """把每一列的方塊位置編成整數 bit mask，供搜尋熱迴圈使用。"""
    return tuple(
        sum(1 << col for col, cell in enumerate(line) if cell)
        for line in shape
    )


ROTATED_SHAPES = {
    piece: rotations(shape)
    for piece, shape in SHAPES.items()
}
ROTATED_SHAPE_MASKS = {
    piece: tuple(shape_row_masks(shape) for shape in piece_rotations)
    for piece, piece_rotations in ROTATED_SHAPES.items()
}


def board_to_row_masks(board):
    """把 20×10 盤面壓成每列一個整數。"""
    return [
        sum(1 << col for col, cell in enumerate(line) if cell)
        for line in board
    ]


def row_masks_to_board(row_masks):
    """將 bit mask 盤面轉回 choose_move 的 0/1 清單格式。"""
    return [
        [(row_mask >> col) & 1 for col in range(COLS)]
        for row_mask in row_masks
    ]


def fits_row_masks(board_masks, shape_masks, row, col, width):
    """以位元運算判斷方塊是否出界或碰撞。"""
    if (row < 0 or row + len(shape_masks) > ROWS
            or col < 0 or col + width > COLS):
        return False
    return all(
        not (board_masks[row + offset] & (shape_mask << col))
        for offset, shape_mask in enumerate(shape_masks)
    )


def drop_row_masks(board_masks, shape_masks, col, width):
    """bit mask 版本的 drop_row，回傳該欄最終落點列。"""
    if not fits_row_masks(board_masks, shape_masks, 0, col, width):
        return None
    row = 0
    while fits_row_masks(board_masks, shape_masks, row + 1, col, width):
        row += 1
    return row


def place_and_clear_row_masks(board_masks, shape_masks, row, col):
    """用列 mask 放置方塊並消行，只複製 20 個整數而非 20×10 格。"""
    updated = board_masks[:]
    for offset, shape_mask in enumerate(shape_masks):
        updated[row + offset] |= shape_mask << col
    remaining = [row_mask for row_mask in updated if row_mask != FULL_ROW_MASK]
    cleared = ROWS - len(remaining)
    return [0] * cleared + remaining, cleared


def board_metrics_from_masks(board_masks):
    """單次掃描 mask 盤面，回傳洞數、總高、最高欄與 bumpiness。"""
    first_rows = [ROWS] * COLS
    occupied_counts = [0] * COLS
    for row, row_mask in enumerate(board_masks):
        for col, bit in enumerate(COLUMN_BITS):
            if row_mask & bit:
                occupied_counts[col] += 1
                if first_rows[col] == ROWS:
                    first_rows[col] = row

    heights = [ROWS - row if row < ROWS else 0 for row in first_rows]
    holes = sum(height - occupied for height, occupied in zip(heights, occupied_counts))
    aggregate_height = sum(heights)
    max_height = max(heights, default=0)
    bumpiness = sum(abs(heights[col] - heights[col + 1]) for col in range(COLS - 1))
    return holes, aggregate_height, max_height, bumpiness


def fits(board, shape, row, col):
    """這個位置會不會出界或碰到已落地的方塊？"""
    for r in range(len(shape)):
        for c in range(len(shape[0])):
            if shape[r][c]:
                y, x = row + r, col + c
                if y < 0 or y >= ROWS or x < 0 or x >= COLS or board[y][x]:
                    return False
    return True


def drop_row(board, shape, col):
    """從頂端一直往下試，回傳最後停住的列；放不下則回傳 None。"""
    if not fits(board, shape, 0, col):
        return None
    row = 0
    while fits(board, shape, row + 1, col):
        row += 1
    return row


def place_and_clear(board, shape, row, col):
    """複製盤面、放入方塊、消掉滿行；不修改原盤面。"""
    new_board = [line[:] for line in board]
    for r in range(len(shape)):
        for c in range(len(shape[0])):
            if shape[r][c]:
                new_board[row + r][col + c] = 1
    remaining = [line for line in new_board if 0 in line]
    cleared = ROWS - len(remaining)
    return [[0] * COLS for _ in range(cleared)] + remaining, cleared


def count_holes(board):
    """同一欄中，上面已經有方塊的空格稱為洞。"""
    holes = 0
    for col in range(COLS):
        covered = False
        for row in range(ROWS):
            if board[row][col]:
                covered = True
            elif covered:
                holes += 1
    return holes


def column_heights(board):
    """回傳各欄從底部到最上方已佔格的高度；空欄高度為 0。"""
    heights = []
    for col in range(COLS):
        for row in range(ROWS):
            if board[row][col]:
                heights.append(ROWS - row)
                break
        else:
            heights.append(0)
    return heights


def board_features(board):
    """回傳洞數、總高度、最高欄與相鄰欄高低差等盤面特徵。"""
    heights = column_heights(board)
    return {
        "holes": count_holes(board),
        "aggregate_height": sum(heights),
        "max_height": max(heights, default=0),
        "bumpiness": sum(
            abs(heights[col] - heights[col + 1])
            for col in range(COLS - 1)
        ),
    }


def score_placement(row, cleared, after):
    """綜合消行與落地後盤面特徵評分；row 越大代表落點越低。"""
    features = board_features(after)
    return score_from_metrics(
        row,
        cleared,
        features["holes"],
        features["aggregate_height"],
        features["max_height"],
        features["bumpiness"],
    )


def score_from_metrics(row, cleared, holes, aggregate_height, max_height, bumpiness):
    """共用權重公式，讓清單版與 bit mask 搜尋的分數完全一致。"""
    multi_clear_pairs = max(0, cleared * (cleared - 1) // 2)
    clear_score = (
        LINE_CLEAR_WEIGHT * cleared
        + MULTI_CLEAR_BONUS * multi_clear_pairs
    )
    return (
        clear_score
        - HOLE_WEIGHT * holes
        - HEIGHT_WEIGHT * aggregate_height
        - MAX_HEIGHT_WEIGHT * max_height
        - BUMPINESS_WEIGHT * bumpiness
        + ROW_WEIGHT * row
    )


def score_placement_masks(row, cleared, after_masks):
    """bit mask 搜尋專用評分，避免建立盤面清單與特徵字典。"""
    return score_from_metrics(
        row,
        cleared,
        *board_metrics_from_masks(after_masks),
    )


def best_placement_score_masks(board_masks, piece):
    """在 mask 盤面試算 NEXT 的所有合法落點，回傳最高單步分數。"""
    best_score = None
    for turns, shape in enumerate(ROTATED_SHAPES[piece]):
        shape_masks = ROTATED_SHAPE_MASKS[piece][turns]
        width = len(shape[0])
        for col in range(COLS - width + 1):
            row = drop_row_masks(board_masks, shape_masks, col, width)
            if row is None:
                continue
            after_masks, cleared = place_and_clear_row_masks(
                board_masks, shape_masks, row, col
            )
            score = score_placement_masks(row, cleared, after_masks)
            if best_score is None or score > best_score:
                best_score = score
    return best_score


def best_placement_score(board, piece):
    """相容的清單版介面；搜尋內部改用整數列 mask。"""
    return best_placement_score_masks(board_to_row_masks(board), piece)


def choose_move(board, piece, next_piece=None, next_weight=NEXT_WEIGHT):
    """以列 bit mask 搜尋目前方塊及 NEXT，回傳格式維持不變。"""
    board_masks = board_to_row_masks(board)
    best = None
    for turns, shape in enumerate(ROTATED_SHAPES[piece]):
        shape_masks = ROTATED_SHAPE_MASKS[piece][turns]
        width = len(shape[0])
        for col in range(COLS - width + 1):
            row = drop_row_masks(board_masks, shape_masks, col, width)
            if row is None:
                continue
            after_masks, cleared = place_and_clear_row_masks(
                board_masks, shape_masks, row, col
            )
            score = score_placement_masks(row, cleared, after_masks)
            if isinstance(next_piece, str) and next_piece in SHAPES:
                next_score = best_placement_score_masks(after_masks, next_piece)
                if next_score is None:
                    next_score = -10000
                score += next_weight * next_score
            if best is None or score > best[0]:
                best = (score, turns, col, row, after_masks)
    if best is None:
        return None
    score, turns, col, row, after_masks = best
    return score, turns, col, row, row_masks_to_board(after_masks)


def find_piece_position(actual, board, shape):
    """以盤面新增的四格定位活動方塊，回傳（列, 欄）。"""
    added_cells = {
        (row, col)
        for row in range(ROWS)
        for col in range(COLS)
        if actual[row][col] and not board[row][col]
    }
    piece_cells = sum(sum(line) for line in shape)
    if len(added_cells) != piece_cells:
        return None

    height, width = len(shape), len(shape[0])
    for row in range(ROWS - height + 1):
        for col in range(COLS - width + 1):
            shape_cells = {
                (row + r, col + c)
                for r in range(height)
                for c in range(width)
                if shape[r][c]
            }
            if shape_cells == added_cells:
                return row, col
    return None


def locate_active_piece(board, piece):
    """讀取活動方塊的實際方向與欄位，用來校正旋轉踢牆或漏按。"""
    actual = capture_board()
    if actual is None:
        return None
    for turns, shape in enumerate(ROTATED_SHAPES[piece]):
        position = find_piece_position(actual, board, shape)
        if position is not None:
            row, col = position
            return turns, row, col
    return None


def find_extra_piece_cells(actual, reference, piece):
    """從與參考盤面的新增格中找出最靠上的活動方塊（任一旋轉方向）。"""
    if not isinstance(piece, str) or piece not in SHAPES:
        return set()
    extra_cells = {
        (row, col)
        for row in range(ROWS)
        for col in range(COLS)
        if actual[row][col] and not reference[row][col]
    }
    candidates = []
    for turns, shape in enumerate(ROTATED_SHAPES[piece]):
        height, width = len(shape), len(shape[0])
        for row in range(ROWS - height + 1):
            for col in range(COLS - width + 1):
                cells = {
                    (row + r, col + c)
                    for r in range(height)
                    for c in range(width)
                    if shape[r][c]
                }
                if cells <= extra_cells:
                    candidates.append((row, col, turns, cells))
    if not candidates:
        return set()
    _, _, _, active_cells = min(
        candidates,
        key=lambda candidate: (candidate[0], candidate[1], candidate[2]),
    )
    return active_cells


def normalize_observation(actual, reference, active_piece):
    """移除可辨識的下落中 NEXT，並清空忽略區，回傳可比較的盤面。"""
    board = [line[:] for line in actual]
    active_cells = find_extra_piece_cells(board, reference, active_piece)
    for row, col in active_cells:
        board[row][col] = 0
    board[:TOP_ROWS_TO_IGNORE] = [[0] * COLS for _ in range(TOP_ROWS_TO_IGNORE)]
    return board


def plausible_move_transition(previous, actual):
    """確認佔格變化接近放入一塊四格方塊並消除 0～4 行。"""
    if previous is None:
        return True
    before_count = sum(sum(line) for line in previous[TOP_ROWS_TO_IGNORE:])
    after_count = sum(sum(line) for line in actual[TOP_ROWS_TO_IGNORE:])
    cell_change = after_count - before_count
    return any(
        abs(cell_change - (4 - COLS * cleared)) <= CELL_DELTA_TOLERANCE
        for cleared in range(5)
    )


def send_move(piece, turns, col):
    """批次送出旋轉／移動鍵後立即 hard drop，避免輸入期間被截圖拖慢。"""
    piece_rotations = ROTATED_SHAPES[piece]
    if not 0 <= turns < len(piece_rotations):
        raise ValueError(f"{piece} 的旋轉次數不正確：{turns}")
    shape = piece_rotations[turns]
    if not 0 <= col <= COLS - len(shape[0]):
        raise ValueError(f"{piece} 旋轉 {turns} 次後，第 {col} 欄超出盤面。")

    if turns:
        pyautogui.press("up", presses=turns, interval=KEY_DELAY)
    start_col = START_COLS[piece][turns]
    distance = col - start_col
    if distance:
        pyautogui.press(
            "right" if distance > 0 else "left",
            presses=abs(distance),
            interval=KEY_DELAY,
        )
    pyautogui.press("space")


def show_board(board):
    print("   0123456789")
    for row, line in enumerate(board):
        print(f"{row:2} " + "".join("#" if cell else "." for cell in line))


def find_board_differences(expected, actual):
    """計算比對區域的差異格，並保留前幾格作為除錯摘要。"""
    difference_count = 0
    examples = []
    for row in range(TOP_ROWS_TO_IGNORE, ROWS):
        for col in range(COLS):
            expected_cell = expected[row][col]
            actual_cell = actual[row][col]
            if expected_cell != actual_cell:
                difference_count += 1
                if len(examples) < DIFF_PREVIEW_COUNT:
                    examples.append((row, col, expected_cell, actual_cell))
    return difference_count, examples


def recover_stable_board(previous_board, expected, active_piece, candidate, stable_reads):
    """預期盤面超時時，等候穩定且符合單塊方塊變化的實際盤面。"""
    if candidate is None:
        print("重試期間未取得有效盤面，無法安全重新同步。")
        return False, None

    candidate_state = candidate[TOP_ROWS_TO_IGNORE:]
    invalid_reads = 0
    last_cell_change = None
    for attempt in range(RECOVERY_RETRY_COUNT + 1):
        if stable_reads >= RECOVERY_STABLE_READS:
            if plausible_move_transition(previous_board, candidate):
                if previous_board is not None:
                    before = sum(sum(line) for line in previous_board[TOP_ROWS_TO_IGNORE:])
                    after = sum(sum(line) for line in candidate[TOP_ROWS_TO_IGNORE:])
                    last_cell_change = after - before
                print(
                    f"預期盤面未吻合；實際盤面連續穩定 {stable_reads} 次，"
                    f"佔格變化 {last_cell_change}，採用實際盤面繼續。"
                )
                return True, candidate

            if (attempt == 0 or attempt % RETRY_LOG_INTERVAL == 0
                    or attempt == RECOVERY_RETRY_COUNT):
                if previous_board is None:
                    last_cell_change = "未知"
                else:
                    before = sum(sum(line) for line in previous_board[TOP_ROWS_TO_IGNORE:])
                    after = sum(sum(line) for line in candidate[TOP_ROWS_TO_IGNORE:])
                    last_cell_change = after - before
                print(
                    f"實際盤面已穩定，但佔格變化 {last_cell_change} 不符合落下一塊方塊；"
                    "繼續確認。"
                )

        if attempt == RECOVERY_RETRY_COUNT:
            break
        time.sleep(RETRY_DELAY)
        raw_board = capture_board()
        if raw_board is None:
            invalid_reads += 1
            stable_reads = 0
            candidate_state = None
            if (invalid_reads == 1 or invalid_reads % RETRY_LOG_INTERVAL == 0
                    or attempt + 1 == RECOVERY_RETRY_COUNT):
                print(f"重新同步時無法取得有效盤面（連續 {invalid_reads} 次），重試中。")
            continue

        invalid_reads = 0
        actual = normalize_observation(raw_board, expected, active_piece)
        actual_state = actual[TOP_ROWS_TO_IGNORE:]
        if candidate_state is not None and actual_state == candidate_state:
            stable_reads += 1
        else:
            stable_reads = 1
            candidate = actual
            candidate_state = actual_state

    if stable_reads >= RECOVERY_STABLE_READS:
        print("實際盤面雖穩定，但佔格變化不合理；不接管以免狀態錯位。")
    else:
        print(
            f"重新同步期間實際盤面未連續穩定 {RECOVERY_STABLE_READS} 次，"
            "仍無法安全接續。"
        )
    return False, candidate


def check_board(expected, previous_board=None, active_piece=None):
    """先比對預期盤面；超時時嘗試從穩定的實際盤面重新同步。"""
    stable_matches = 0
    stable_actual_reads = 0
    previous_actual_state = None
    invalid_reads = 0
    last_actual = None
    for attempt in range(RETRY_COUNT + 1):
        raw_board = capture_board()
        if raw_board is None:
            invalid_reads += 1
            stable_matches = 0
            stable_actual_reads = 0
            previous_actual_state = None
            if (attempt == 0 or attempt % RETRY_LOG_INTERVAL == 0
                    or attempt == RETRY_COUNT):
                print(
                    f"無法取得有效盤面（已重拍 {attempt}/{RETRY_COUNT} 次，"
                    f"連續失敗 {invalid_reads} 次），重試中。"
                )
        else:
            invalid_reads = 0
            actual = normalize_observation(raw_board, expected, active_piece)
            actual_state = actual[TOP_ROWS_TO_IGNORE:]
            if actual_state == previous_actual_state:
                stable_actual_reads += 1
            else:
                stable_actual_reads = 1
                previous_actual_state = actual_state
            last_actual = actual

            if actual_state == expected[TOP_ROWS_TO_IGNORE:]:
                stable_matches += 1
                if stable_matches >= STABLE_MATCHES_REQUIRED:
                    if attempt > 0:
                        print(
                            f"重拍 {attempt} 次後，盤面連續 "
                            f"{stable_matches} 次一致，繼續。"
                        )
                    return True, actual
            else:
                had_match = stable_matches > 0
                stable_matches = 0
                difference_count, examples = find_board_differences(expected, actual)
                should_log = (
                    attempt == 0
                    or had_match
                    or attempt % RETRY_LOG_INTERVAL == 0
                    or attempt == RETRY_COUNT
                )
                if should_log:
                    preview = ", ".join(
                        f"r{row}c{col}:{expected_cell}->{actual_cell}"
                        for row, col, expected_cell, actual_cell in examples
                    )
                    print(
                        f"盤面不一致（已重拍 {attempt}/{RETRY_COUNT} 次，"
                        f"差異 {difference_count} 格；前幾格〔0 起算，預期→實際〕："
                        f"{preview}）。"
                    )
        if attempt < RETRY_COUNT:
            time.sleep(RETRY_DELAY)

    print(
        f"原預期盤面重試達上限 {RETRY_COUNT} 次；"
        f"最後有效盤面連續穩定 {stable_actual_reads} 次，嘗試重新同步。"
    )
    return recover_stable_board(
        previous_board, expected, active_piece, last_actual, stable_actual_reads
    )


def wait_for_first_piece():
    """等新遊戲第一塊落到底部，並連續讀到穩定的四格盤面。"""
    previous_board = None
    stable_reads = 0
    visible_cells = 0
    on_bottom_row = False
    invalid_reads = 0
    for attempt in range(RETRY_COUNT + 1):
        actual = capture_board()
        if actual is None:
            invalid_reads += 1
            previous_board = None
            stable_reads = 0
            if (attempt == 0 or attempt % RETRY_LOG_INTERVAL == 0
                    or attempt == RETRY_COUNT):
                print(
                    f"等待第一塊時無法取得有效盤面（重拍 {attempt}/{RETRY_COUNT} 次，"
                    f"連續失敗 {invalid_reads} 次）。"
                )
            if attempt < RETRY_COUNT:
                time.sleep(RETRY_DELAY)
            continue

        invalid_reads = 0
        # 第一塊必定落在底部四列；上方忽略區可以有新方塊，但其餘區域應只有四格。
        bottom_region = actual[ROWS - 4:]
        bottom_cells = sum(sum(line) for line in bottom_region)
        visible_cells = sum(sum(line) for line in actual[TOP_ROWS_TO_IGNORE:])
        on_bottom_row = any(actual[-1])
        landed = visible_cells == 4 and bottom_cells == 4 and on_bottom_row
        if (landed and previous_board is not None
                and bottom_region == previous_board[ROWS - 4:]):
            stable_reads += 1
        elif landed:
            previous_board = actual
            stable_reads = 1
        else:
            previous_board = None
            stable_reads = 0

        if stable_reads >= STABLE_MATCHES_REQUIRED:
            if attempt > 0:
                print(f"重拍 {attempt} 次後，確認第一塊已穩定落地。")
            return actual

        if (attempt == 0 or attempt % RETRY_LOG_INTERVAL == 0
                or attempt == RETRY_COUNT):
            print(
                f"等待第一塊穩定（重拍 {attempt}/{RETRY_COUNT} 次；"
                f"下方讀到 {visible_cells}/4 格，底列有方塊：{on_bottom_row}）。"
            )
        if attempt < RETRY_COUNT:
            time.sleep(RETRY_DELAY)

    return None


def countdown():
    print(f"{START_DELAY} 秒後讀取畫面，請切回遊戲並確認遊戲有鍵盤焦點。")
    time.sleep(START_DELAY)


def inspect_screen():
    """只觀察，不發出遊戲按鍵。"""
    countdown()
    image, board = capture_screen_with_board()
    if board is None:
        print("無法取得有效盤面截圖，請檢查螢幕座標與截圖權限。")
        return
    show_board(board)
    piece, votes = read_next_safely(image)
    print(f"NEXT 辨識結果：{piece}；各顏色票數：{votes}")


def play():
    """從新遊戲開始：記住 NEXT，放棄第一塊，之後重複試算與執行。"""
    countdown()
    image, board = capture_screen_with_board()
    if board is None:
        print("無法取得有效盤面，請檢查螢幕座標與截圖權限。")
        return
    if any(any(line) for line in board[TOP_ROWS_TO_IGNORE:]):
        print("盤面下方不是空的；請從新的遊戲開始，並檢查座標。")
        return
    current, _ = read_next_safely(image)
    if current is None:
        current, _ = read_next_with_retries()
    if current is None:
        print("無法辨識 NEXT，請先執行 --check。")
        return
    print(f"記住下一塊 {current}，讓第一塊直接落下。")
    pyautogui.press("space")
    time.sleep(SETTLE_DELAY)
    board = wait_for_first_piece()
    if board is None:
        print("第一塊未能穩定確認，停止；請檢查焦點、座標和等待時間。")
        return
    # 頂端列可能包含下一塊的動畫；預期盤面在這些列有固定方塊時則停止。
    board[:TOP_ROWS_TO_IGNORE] = [[0] * COLS for _ in range(TOP_ROWS_TO_IGNORE)]

    while True:
        next_piece, _ = read_next_with_retries()
        if next_piece is None:
            active_position = None
            for attempt in range(ACTIVE_PIECE_READ_ATTEMPTS):
                active_position = locate_active_piece(board, current)
                if active_position is not None:
                    break
                if attempt + 1 < ACTIVE_PIECE_READ_ATTEMPTS:
                    time.sleep(KEY_DELAY)
            if active_position is None:
                print("NEXT 與活動方塊均無法辨識；可能遊戲已結束或畫面未穩定，停止。")
                return
            print("NEXT 無法辨識；本回合改用單步評估。若仍無法同步，將停止以避免控制錯塊。")
        move = choose_move(board, current, next_piece)
        if move is None:
            print("沒有可放的位置，停止。")
            return
        score, turns, col, row, expected = move
        print(f"{current}：轉 {turns} 次，放第 {col} 欄、第 {row} 列，評分 {score}", flush=True)
        send_move(current, turns, col)
        time.sleep(SETTLE_DELAY)
        if any(any(line) for line in expected[:TOP_ROWS_TO_IGNORE]):
            print("堆疊已接近頂端，無法安全排除下落中的方塊，停止。")
            return
        board_ready, actual = check_board(expected, board, next_piece)
        if not board_ready:
            print("無法取得可安全接續的穩定盤面，停止。請檢查座標、按鍵、動畫等待時間與辨識門檻。")
            print("試算盤面：")
            show_board(expected)
            if actual is not None:
                print("最後讀到的盤面（上方動態列已排除）：")
                show_board(actual)
            else:
                print("重試期間未能取得有效畫面盤面。")
            return
        board = actual
        if next_piece is None:
            print("本回合已完成盤面同步，但 NEXT 仍未知；為避免控制錯誤方塊，停止。")
            return
        current = next_piece


def demo():
    """不讀取螢幕、不按鍵，示範在一個盤面試放 T。"""
    board = [[0] * COLS for _ in range(ROWS)]
    board[-1] = [1, 1, 1, 0, 0, 0, 1, 1, 1, 1]
    print("試算前：")
    show_board(board)
    score, turns, col, row, after = choose_move(board, "T")
    print(f"T：轉 {turns} 次，放第 {col} 欄、第 {row} 列，評分 {score}")
    print("試算後：")
    show_board(after)


def build_argument_parser():
    """建立互斥的命令列模式；未指定模式時執行安全的 demo。"""
    parser = argparse.ArgumentParser(
        description="俄羅斯方塊 bot：不帶參數試算，或選擇 --check / --play。"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="檢查螢幕座標與 NEXT 辨識")
    mode.add_argument("--play", action="store_true", help="開始自動遊戲")
    return parser


def configure_console_output():
    """避免 Windows 終端機編碼不支援中文字元時，啟動訊息直接失敗。"""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except (OSError, TypeError, ValueError):
                pass


def main(argv=None):
    """解析命令列、輸出啟動／結束狀態，並回傳程序結束碼。"""
    arguments = sys.argv[1:] if argv is None else list(argv)
    argument_text = " ".join(arguments) if arguments else "（無參數）"
    exit_code = 0
    try:
        configure_console_output()
        print(f"[START] tetris_bot_simple.py；參數：{argument_text}", flush=True)
        args = build_argument_parser().parse_args(arguments)
        if args.play:
            print("[MODE] --play：開始自動遊戲。", flush=True)
            check_settings()
            play()
        elif args.check:
            print("[MODE] --check：檢查畫面設定。", flush=True)
            check_settings()
            inspect_screen()
        else:
            print("[MODE] demo：只試算，不操作遊戲。", flush=True)
            demo()
    except (pyautogui.FailSafeException, KeyboardInterrupt):
        print("\n[STOP] 使用者中斷或觸發 PyAutoGUI 安全停止。", flush=True)
        exit_code = 130
    except SystemExit as error:
        # argparse 的 --help 與參數錯誤也會經過 finally 印出結束狀態。
        exit_code = error.code if isinstance(error.code, int) else 1
    except ValueError as error:
        print(f"[CONFIG ERROR] {error}", flush=True)
        exit_code = 2
    except Exception as error:
        print(f"[ERROR] {type(error).__name__}: {error}", flush=True)
        traceback.print_exc()
        exit_code = 1
    finally:
        print(f"[END] tetris_bot_simple.py；結束碼：{exit_code}", flush=True)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
