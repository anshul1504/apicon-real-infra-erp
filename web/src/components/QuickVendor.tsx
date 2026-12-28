import { useState } from "react";
import { App, Form, Input, Modal, Select } from "antd";
import { api, errorText } from "../lib/api";

export type QuickVen = { id: string; name: string; type: string; city: string; categoryIds: string[] };

/** Add a vendor while sourcing: active at once so it can be invited; vendor team completes KYC later. */
export default function QuickVendor({ open, projectId, initialName, onClose, onAdded }: {
  open: boolean; projectId: string; initialName?: string; onClose: () => void; onAdded: (v: QuickVen) => void;
}) {
  const [form] = Form.useForm();
  const [busy, setBusy] = useState(false);
  const { message } = App.useApp();
  const save = async (v: any) => {
    setBusy(true);
    try {
      const out = await api<QuickVen>(`/projects/${projectId}/rfq-vendors`, { method: "POST", body: v });
      message.success(`${out.name} added`);
      onAdded(out); form.resetFields(); onClose();
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <Modal open={open} title="Add vendor" okText="Add" confirmLoading={busy} onCancel={onClose} onOk={() => form.submit()} destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={save} requiredMark="optional" initialValues={{ name: initialName, vendorType: "supplier" }}>
        <Form.Item name="name" label="Vendor name" rules={[{ required: true, message: "Enter name" }]}><Input autoFocus /></Form.Item>
        <div className="vq-terms">
          <Form.Item name="phone" label="Phone"><Input /></Form.Item>
          <Form.Item name="email" label="Email" rules={[{ type: "email" }]}><Input /></Form.Item>
          <Form.Item name="city" label="City"><Input /></Form.Item>
          <Form.Item name="gstin" label="GSTIN"><Input maxLength={15} style={{ textTransform: "uppercase" }} /></Form.Item>
          <Form.Item name="contact" label="Contact person"><Input /></Form.Item>
          <Form.Item name="vendorType" label="Type"><Select options={[{ value: "supplier", label: "Material supplier" }, { value: "contractor", label: "Sub-contractor" }, { value: "service", label: "Service provider" }]} /></Form.Item>
        </div>
      </Form>
    </Modal>
  );
}
