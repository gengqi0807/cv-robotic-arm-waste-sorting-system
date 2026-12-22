# -*- coding: utf-8 -*-
"""
任务2：语音识别推理（Atlas 200I DK A2）

按课程《任务2》的 7 个步骤实现，只用 3 个文件：
    offline_encoder.om / sample.wav / vocab.txt

实现参照昇腾社区官方样例：
    https://gitee.com/ascend/ascend_community_projects  （310B 分支 SpeechRecognition/main.py）

★ 关键点（之前跑出空串的原因）：
    compute_fbank 里必须先做 waveform = waveform * (1 << 15)
    torchaudio.load 读出来的波形是 [-1, 1] 归一化值，
    而 WeNet 的 fbank 是按 int16 幅度（±32768）算的，不放大 32768 倍，
    log-mel 特征整体偏低约 20，模型认为是"静音"，于是全输出 blank。

运行：
    cd /home/HwHiAiUser/speech_recognition
    /usr/bin/python3 speech_recognition.py

预期输出：
    智能语音作为智能时代人机交互的关键接口各行各业爆发式的场景需求驱动行业发展进入黄金期
"""
import numpy as np
import torch
import torchaudio
import torchaudio.compliance.kaldi as kaldi

from ais_bench.infer.interface import InferSession

# 官方样例用 swig_decoders.map_batch 做 token->文本 映射；
# 板子上如果没装，就用下面等价的本地实现。
try:
    from swig_decoders import map_batch as _map_batch_swig
    HAS_SWIG = True
except Exception:
    HAS_SWIG = False


# ---------- 步骤 1：导入包（见上方） ----------


# ---------- 步骤 2：定义统一音频长度的方法 ----------
def pad_sequence(seq_feature, batch_first=True, padding_value=0, max_len=1478):
    """长度大于 max_len 则截断，小于则用 padding_value 填充。"""
    feature_shape = seq_feature.shape
    feat_len = feature_shape[0]
    if feat_len > max_len:                       # 超长：直接截断
        return seq_feature[:max_len].unsqueeze(0)

    batch_size = 1
    trailing_dims = feature_shape[1:]
    if batch_first:
        out_dims = (batch_size, max_len) + trailing_dims
    else:
        out_dims = (max_len, batch_size) + trailing_dims

    out_tensor = seq_feature.data.new(*out_dims).fill_(padding_value)
    if batch_first:
        out_tensor[0, :feat_len, ...] = seq_feature
    else:
        out_tensor[:feat_len, 0, ...] = seq_feature
    return out_tensor


# ---------- 步骤 3：定义音频重采样的方法 ----------
def resample(waveform, sample_rate, resample_rate=16000):
    """采样率不符合模型输入时重采样。"""
    waveform = torchaudio.transforms.Resample(
        orig_freq=sample_rate, new_freq=resample_rate)(waveform)
    return waveform, resample_rate


# ---------- 步骤 4：定义提取音频 fbank 特征的方法 ----------
def compute_fbank(waveform,
                  sample_rate,
                  num_mel_bins=80,
                  frame_length=25,
                  frame_shift=10,
                  dither=0.0):
    """提取 fbank 特征。

    ★ 必须先乘 (1 << 15)：把 [-1,1] 的波形还原成 int16 幅度，
      否则 log-mel 值整体偏低，模型输出全 blank。
    """
    waveform = waveform * (1 << 15)
    mat = kaldi.fbank(waveform,
                      num_mel_bins=num_mel_bins,
                      frame_length=frame_length,
                      frame_shift=frame_shift,
                      dither=dither,
                      energy_floor=0.0,
                      sample_frequency=sample_rate)
    return mat


# ---------- 步骤 5：定义加载文本映射字典的方法 ----------
def load_vocab(txt_path):
    """vocab.txt 每行 "token id"，返回 list（下标即 token id）。"""
    vocabulary = []
    with open(txt_path, "r", encoding="utf-8") as fin:
        for line in fin:
            arr = line.strip().split()
            if len(arr) != 2:
                continue
            vocabulary.append(arr[0])
    return vocabulary


def map_batch_local(hyps, vocabulary, num_processes=1, is_bpe=True, blank_id=0):
    """token id 序列 -> 文本（等价于 swig_decoders.map_batch）。"""
    results = []
    for seq in hyps:
        chars = []
        prev = -1
        for idx in seq:
            idx = int(idx)
            if idx != prev and idx != blank_id:
                if 0 <= idx < len(vocabulary):
                    token = vocabulary[idx]
                    if token not in ("<blank>", "<unk>", "<sos/eos>"):
                        if token == "\u2581":
                            chars.append(" ")
                        else:
                            chars.append(token.replace("\u2581", " "))
            prev = idx
        results.append("".join(chars).replace(" ", ""))
    return results


# ---------- 步骤 6：定义 WeNet 模型的推理功能 ----------
class WeNetASR:
    """WeNet 模型推理实现"""

    def __init__(self, model_path, vocab_path):
        # 加载文本映射字典
        self.vocabulary = load_vocab(vocab_path)
        # 初始化推理模型
        self.model = InferSession(0, model_path)
        # 获取模型允许的最大音频长度（输入 speech 形状 [1, T, 80]）
        self.max_len = self.model.get_inputs()[0].shape[1]

    def transcribe(self, wav_file):
        """语音转文本的推理调用接口。"""
        feats_pad, feats_lengths = self.preprocess(wav_file)
        output = self.model.infer([feats_pad, feats_lengths])
        return self.post_process(output)

    def preprocess(self, wav_file):
        """语音预处理：加载音频 → 重采样 → fbank → 统一长度。"""
        waveform, sample_rate = torchaudio.load(wav_file)

        waveform = waveform.mean(dim=0, keepdim=True)
        waveform, sample_rate = resample(waveform, sample_rate, resample_rate=16000)
        feature = compute_fbank(waveform, sample_rate)
        feats_lengths = np.array([min(feature.shape[0], self.max_len)]).astype(np.int32)

        feats_pad = pad_sequence(feature,
                                 batch_first=True,
                                 padding_value=0,
                                 max_len=self.max_len)
        feats_pad = feats_pad.numpy().astype(np.float32)
        return feats_pad, feats_lengths

    def post_process(self, output):
        """语音后处理：取模型束搜索的 top-1 序列，映射成文本。"""
        encoder_out, encoder_out_lens, ctc_log_probs, \
            beam_log_probs, beam_log_probs_idx = output
        batch_size = beam_log_probs.shape[0]

        num_processes = batch_size
        log_probs_idx = beam_log_probs_idx[:, :, 0]        # 每帧 top-1
        batch_sents = []
        for idx, seq in enumerate(log_probs_idx):
            batch_sents.append(seq[:encoder_out_lens[idx]].tolist())

        # 优先用官方依赖 swig_decoders；但不同版本接口不一致
        # （有的版本 map_batch 内部又去调 _swig_decoders.map_batch，那个子模块没有），
        # 所以调用失败就退回本地等价实现。
        if HAS_SWIG:
            try:
                return _map_batch_swig(batch_sents, self.vocabulary,
                                       num_processes, True, 0)[0]
            except Exception as e:
                print("[提示] swig_decoders 不可用（%s），改用本地解码" % e)
        return map_batch_local(batch_sents, self.vocabulary)[0]


# ---------- 步骤 7：运行样例 ----------
def main():
    model_path = "offline_encoder.om"
    vocab_path = "vocab.txt"
    wav_file = "sample.wav"

    model = WeNetASR(model_path, vocab_path)
    txt = model.transcribe(wav_file)
    print(txt)


if __name__ == "__main__":
    main()
