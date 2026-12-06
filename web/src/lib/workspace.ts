import {useQuery} from '@tanstack/react-query';
import {api} from './api';
import {useCtx} from './context';
/** Project-wide summaries use the server's scoped totals and action grants. */
export function useWorkspace(){
 const {entity,project}=useCtx();
 return useQuery({queryKey:['workspace-overview',entity?.id,project?.id],enabled:!!entity,
  queryFn:()=>api(`/workspace/overview?${new URLSearchParams({entity:entity!.id,...project?{project:project.id}:{}})}`),refetchInterval:60000});
}
