import { useEffect, useState } from "react";
import { Avatar } from "antd";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { initials } from "../lib/nav";
export default function UserAvatar({id,name,hasAvatar,version,size=40,className}: {id:string;name:string;hasAvatar?:boolean;version?:number;size?:number;className?:string}){
 const [src,setSrc]=useState<string>();
 const photo=useQuery({queryKey:["avatar",id,version],queryFn:()=>api<Blob>(`/users/${id}/avatar`,{responseType:"blob"}),enabled:!!id&&!!hasAvatar,staleTime:300000,retry:false});
 useEffect(()=>{if(!hasAvatar||!photo.data){setSrc(undefined);return;}const url=URL.createObjectURL(photo.data);setSrc(url);return()=>URL.revokeObjectURL(url);},[photo.data,hasAvatar]);
 return <Avatar size={size} src={src} className={className} alt={`${name} profile photo`}>{initials(name)}</Avatar>;
}
