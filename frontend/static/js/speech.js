(() => {
 let generation=0;
 const output=document.getElementById('speech-result');
 async function start(){
   const current=++generation;
   output.textContent='正在通过机械臂声卡录音（5秒），请面向设备说话…';
   try{
     const response=await fetch('/api/speech/recognize',{method:'POST'});
     const result=await response.json();
     if(current!==generation)return;
     if(!response.ok)throw new Error(result.error||'识别失败');
     output.textContent=result.text||'未识别到文字，请重试。';
   }catch(error){if(current===generation)output.textContent=error.message;throw error;}
 }
 function stop(){generation++;output.textContent='已请求停止录音；已进入推理的请求结果将忽略。';}
 window.RobotSpeech={start,stop};
 document.getElementById('speech-start').addEventListener('click',()=>start().catch(()=>{}));
 document.getElementById('speech-stop').addEventListener('click',()=>{stop();fetch('/api/speech/stop',{method:'POST'}).catch(()=>{});});
})();
