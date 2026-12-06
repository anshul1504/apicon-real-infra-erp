import { Component, type ReactNode } from "react";
import { Button, Result } from "antd";

/** Never leave users on a blank white page: show what failed and a way back. */
export default class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error) { console.error("UI error", error); }
  componentDidUpdate(prev: { resetKey?: string }) { if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null }); }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <Result status="warning" title="This screen hit a problem" subTitle={this.state.error.message}
        extra={[<Button key="r" type="primary" onClick={() => window.location.reload()}>Reload</Button>,
          <Button key="h" onClick={() => { window.location.href = "/"; }}>All modules</Button>]} />
    );
  }
}
