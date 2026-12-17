/* Held poses trigger once; physical emergency stop remains necessary. */
class GestureControl {
  constructor(send, changed, now = () => Date.now()) {
    this.send=send; this.changed=changed; this.features=['连续分拣','单次分拣','叠罗汉','积木搬运工','语音识别','表情互动'];
    this.index=0; this.enabled=false; this.last=null; this.pending=false;
  }
  reset(){this.last=null;}
  async accept(intent){
    if(!intent){this.last=null;return;}
    if(this.last===intent)return;
    this.last=intent;
    if(intent==='previous_feature'||intent==='next_feature'){
      this.index=(this.index+(intent==='next_feature'?1:this.features.length-1))%this.features.length;
      this.changed(this,'已选择，请握拳启动；张掌停止。');return;
    }
    if(!['start','stop'].includes(intent))return;
    if(!this.enabled){this.changed(this,'请先启用设备控制。');return;}
    if(this.pending && intent!=='stop')return;
    if(intent==='start')this.pending=true;
    try {
      const message = await this.send(this.index, intent);
      this.changed(this, message || (intent === 'stop' ? '已发送停止请求（非硬件急停）。' : '请求已完成。'));
    }
    catch(error){this.changed(this,error.message);}
    finally{if(intent==='start')this.pending=false;}
  }
}
window.GestureControl=GestureControl;
