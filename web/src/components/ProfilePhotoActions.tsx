import { useRef, useState } from "react";
import { App, Button, Space } from "antd";
import { CameraOutlined, DeleteOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { api,errorText } from "../lib/api";
import type { Row } from "../pages/settings/settingsConfig";
export default function ProfilePhotoActions({user,onSaved}:{user:Row;onSaved?:(row:Row)=>void}){
 const input=useRef<HTMLInputElement>(null);const [busy,setBusy]=useState(false);const {message}=App.useApp();const qc=useQueryClient();
 const send=async(file?:File)=>{
  if(file&&(!["image/jpeg","image/png","image/webp"].includes(file.type)||file.size>2*1024*1024)){message.error("Choose a JPG, PNG or WebP photo up to 2 MB.");return;}
  const body=new FormData();body.append("expectedVersion",String(user.version));if(file)body.append("file",file);
  setBusy(true);
  try{const saved=await api<Row>("/me/avatar",{method:file?"POST":"DELETE",body});onSaved?.(saved);await Promise.all([qc.invalidateQueries({queryKey:["me"]}),qc.invalidateQueries({queryKey:["my-profile"]}),qc.invalidateQueries({queryKey:["settings-record","users",user.id]}),qc.invalidateQueries({queryKey:["settings-ref","users"]}),qc.invalidateQueries({queryKey:["settings","users"]})]);message.success(file?"Profile photo updated":"Profile photo removed");}
  catch(e){message.error(errorText(e));}finally{setBusy(false);if(input.current)input.current.value="";}
 };
 return <Space wrap><input ref={input} type="file" accept="image/jpeg,image/png,image/webp" aria-label="Profile photo file" hidden onChange={e=>{const f=e.target.files?.[0];if(f)send(f);}}/><Button icon={<CameraOutlined/>} onClick={()=>input.current?.click()} loading={busy}>{user.has_avatar?"Change photo":"Upload photo"}</Button>{user.has_avatar&&<Button icon={<DeleteOutlined/>} disabled={busy} onClick={()=>send()}>Remove photo</Button>}</Space>;
}
