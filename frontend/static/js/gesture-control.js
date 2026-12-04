/* Explicit opt-in. Confirmation is consumed before sending any motion command. */
class GestureControl {
  constructor(send, changed, now = () => Date.now()) {
    this.send = send; this.changed = changed; this.now = now;
    this.features = ['连续分拣', '单次分拣', '叠罗汉', '积木搬运工'];
    this.index = 0; this.enabled = false; this.confirmedUntil = 0;
    this.last = null; this.pending = false;
  }
  reset() { this.confirmedUntil = 0; this.last = null; }
  async accept(intent) {
    if (!intent) { this.last = null; return; }
    if (this.pending || this.last === intent) return;
    this.last = intent;
    if (intent === 'previous_feature' || intent === 'next_feature') {
      this.index = (this.index + (intent === 'next_feature' ? 1 : 3)) % 4;
      this.confirmedUntil = 0;
      this.changed(this, '请张开五指确认当前功能，再握拳启动。');
    } else if (intent === 'confirm') {
      this.confirmedUntil = this.now() + 10000;
      this.changed(this, '已确认，10 秒内握拳启动；切换功能会取消确认。');
    } else if (intent === 'start') {
      if (!this.enabled || this.confirmedUntil <= this.now()) {
        this.changed(this, '未启动：请先启用设备控制，并张掌确认当前功能。'); return;
      }
      this.confirmedUntil = 0; this.pending = true;
      try {
        await this.send(this.index);
        this.changed(this, '设备已接受命令，请在工作台查看执行状态。');
      } catch (error) {
        this.changed(this, '未确认启动：' + error.message + '；检查设备状态，重新确认后再试。');
      } finally { this.pending = false; }
    }
  }
}
window.GestureControl = GestureControl;
